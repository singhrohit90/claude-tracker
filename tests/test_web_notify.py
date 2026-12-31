"""Tests for plan 05.1-06 (NOTE-02, NOTE-03): the page server's notifier applies tracker.notify_wanted to the due list
right after notify_due (switched-off kinds, muted projects, muted sessions and the ids a row continued after /clear),
never replays what it held back, takes a config change at the next look and fails open (a filter error shows the due
notifications and logs one type-only line).
Run: python -m unittest discover -s tests -p "test_web_notify.py"

Every test runs in its own temp TRACKER_HOME (<tmp>/.claude) with HOME and USERPROFILE = <tmp>, CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed. register_app and register_scheme are mocks, every notification goes to a fake send, and off
Windows notify_on is patched to the "notify" rule alone so the logic runs in WSL too; no real notification is shown.

Helpers copied from tests/test_web.py Notify with these changes: the home is <tmp>/.claude with HOME and USERPROFILE
beside it and the paths asserted inside the temp root; register_app is mocked too; tracker.needs_you returns
self.blocked (a fake, unless fake_needs is False); tracker._alias and tracker._prev are saved, emptied and restored;
the off-Windows notify_on goes through tracker_web.notify_switch; one look goes through _notify_once with a fake send.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_web  # noqa: E402

AREAS = [{"name": "alpha", "env": "windows", "folders": ["C:/code/alpha"]},
         {"name": "Büro", "env": "wsl", "folders": ["~/buero"]}]
OLD = {"areas": AREAS, "ignore": ["C:/skip"], "notify_after": 5, "x_custom": [1, {"y": "z"}]}   # before this phase
MARK = "ZQ<b>9"


def sid(n):
    """A session id shaped like Claude Code's."""
    return f"{n:08d}-1111-4111-8111-111111111111"


SID_M = sid(9)
FIRST = "aaaaaaaa-1111-4111-8111-111111111111"
AFTER = "bbbbbbbb-2222-4222-8222-222222222222"
ALPHA = "C:/code/alpha/app"      # in the Windows area alpha
WIN_OTHER = "C:/elsewhere"       # Windows Others
BUERO = "/home/dev/buero/x"      # with host "wsl": the WSL area Büro
WSL_OTHER = "/srv/x"             # with host "wsl": WSL Others

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
MS = int(T0.timestamp() * 1000)


def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def write_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def append_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def read_json(file):
    with open(file, encoding="utf-8") as f:
        return json.load(f)


def read_text(file):
    if not os.path.exists(file):
        return ""
    with open(file, encoding="utf-8") as f:
        return f.read()


def patch_env(test, home, tmp):
    """This process's os.environ for one test: TRACKER_HOME = home, HOME = USERPROFILE = tmp, no CLAUDE_CONFIG_DIR
    or TRACKER_BACKUP; restored after the test."""
    env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home, "HOME": tmp, "USERPROFILE": tmp})
    env.start()
    test.addCleanup(env.stop)
    os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
    os.environ.pop("TRACKER_BACKUP", None)


_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects", "_prev")
_W_STATE = ("_page_wsl", "_scheme_ok")


def _save_state(test, module, names):
    saved = {}
    for n in names:
        if hasattr(module, n):
            v = getattr(module, n)
            saved[n] = (v, dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)

    def restore():
        for n, (obj, content) in saved.items():
            if isinstance(obj, dict):
                obj.clear()
                obj.update(content)
            elif isinstance(obj, list):
                obj[:] = content
            setattr(module, n, obj)
    test.addCleanup(restore)


class NotifyCase(unittest.TestCase):
    """One notifier state dict, looked at through tracker_web._notify_once with a fake send. fake_needs: needs_you
    returns copies of self.blocked."""
    fake_needs = True

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        os.makedirs(self.personal)
        patch_env(self, self.personal, self.tmp)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.home(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log")):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._prev = {}, {}
        for cache in (tracker._last_good_by, tracker._found, tracker._ask_files, tracker._ask_text):
            cache.clear()
        tracker_web._page_wsl[0] = 0.0
        self.app = unittest.mock.Mock(return_value=False)
        self.patch(tracker_web, "register_app", self.app)
        self.scheme = unittest.mock.Mock(return_value=False)
        self.patch(tracker_web, "register_scheme", self.scheme)
        if os.name != "nt":   # notify_on() is False off Windows; these tests are about the logic
            self.patch(tracker_web, "notify_on", lambda cfg=None: tracker_web.notify_switch(cfg))
        self.state, self.sent, self.blocked = {}, [], {}
        if self.fake_needs:
            self.needs = unittest.mock.Mock(
                side_effect=lambda alive=None, wsl=None: {k: dict(v) for k, v in self.blocked.items()})
            self.patch(tracker, "needs_you", self.needs)

    def patch(self, target, name, value):
        p = unittest.mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)
        return p

    def send(self, *a):
        self.sent.append(a[-1])   # the session id

    def look(self, now):
        return tracker_web._notify_once(self.state, send=self.send, now=now)

    def config(self, obj):
        write_json(tracker.shared_path("tracker-config.json"), obj)

    def fresh(self, now=900.0):
        """One look with nothing blocked, so the notifier started before every entry of the test."""
        saved, self.blocked = self.blocked, {}
        self.look(now)
        self.blocked = saved

    def log(self):
        return read_text(tracker.path("tracker.log"))

    def entry(self, cwd=WIN_OTHER, host="", since=1000.0, why="approve Bash", episode=None, pid=1):
        return {"pid": pid, "host": host, "cwd": cwd, "since": dt.datetime.fromtimestamp(since, dt.timezone.utc),
                "name": "n", "why": why, "episode": episode}

    def prompt(self, **kw):
        return self.entry(**kw)

    def question(self, text="Push now?", **kw):
        return self.entry(why="asks: " + text, episode="asks: " + text, **kw)

    def events(self, *rows):
        append_jsonl(os.path.join(self.personal, "session-events.jsonl"), rows)

    def status(self, pid, session, **kw):
        """The status file of a running Claude Code session (pid) in the personal folder."""
        d = {"pid": pid, "sessionId": session, "cwd": self.proj, "name": f"n{pid}", "kind": "interactive",
             "entrypoint": "cli", "startedAt": MS, "statusUpdatedAt": MS, **kw}
        write_json(os.path.join(self.personal, "sessions", f"{pid}.json"), d)


# ---------------------------------------------------------------- Task 2: the filter

class Filter(NotifyCase):
    def test_kind_project_and_session_are_each_not_sent(self):
        self.config({"areas": AREAS, "notify_kinds": {"prompt": True, "question": False},
                     "notify_mute": {"areas": [{"env": "windows", "name": "alpha"}], "sessions": [SID_M]}})
        self.fresh()
        tracker._alias = {sid(6): SID_M}   # sid(6) is the live id of the muted row (after /clear)
        self.blocked = {sid(1): self.prompt(),                            # Windows Others: shown
                        sid(2): self.question(),                          # a question: kind off
                        sid(3): self.prompt(cwd=ALPHA),                   # the muted project alpha
                        SID_M: self.prompt(host="wsl", cwd=BUERO),        # the muted session
                        sid(5): self.prompt(host="wsl", cwd=WSL_OTHER),   # WSL Others: shown
                        sid(6): self.prompt()}                            # shows on the muted row
        self.assertEqual(self.look(1010.0), 2)
        self.assertEqual(self.sent, [sid(1), sid(5)])
        for key in ((sid(1), 1), (sid(2), 1, "asks: Push now?"), (sid(3), 1), (SID_M, 1), (sid(5), 1), (sid(6), 1)):
            self.assertIn(key, self.state["sent"])
        self.assertEqual(self.scheme.call_count, 1)

    def test_no_replay_after_unmute_and_the_next_one_is_sent(self):
        self.config({"notify_mute": {"areas": [], "sessions": [SID_M]}})
        self.blocked = {SID_M: self.prompt(since=1000.0)}
        self.assertEqual(self.look(1010.0), 0)
        self.assertIn((SID_M, 1), self.state["sent"])
        self.assertEqual((self.app.call_count, self.scheme.call_count), (0, 0))
        self.config({})   # unmuted: the same blocking is not shown later
        self.assertEqual(self.look(1020.0), 0)
        self.assertEqual(self.look(1100.0), 0)
        self.blocked = {SID_M: self.prompt(since=1200.0, why="approve Write")}   # the next blocking
        self.assertEqual(self.look(1201.0), 0)
        self.assertEqual(self.look(1206.0), 1)
        self.assertEqual(self.sent, [SID_M])
        self.assertEqual(self.scheme.call_count, 1)

    def test_both_kinds_off_is_not_notify_off(self):
        self.config({"notify_kinds": {"prompt": False, "question": False}})
        self.fresh()
        n0 = self.needs.call_count
        self.blocked = {sid(1): self.prompt(), sid(2): self.question()}
        self.assertEqual(self.look(1010.0), 0)
        self.assertEqual(self.needs.call_count, n0 + 1)
        self.assertIn((sid(1), 1), self.state["sent"])
        self.assertIn((sid(2), 1, "asks: Push now?"), self.state["sent"])
        self.assertEqual((self.app.call_count, self.scheme.call_count), (0, 0))
        self.config({})   # both on again: what was held back is handled
        self.assertEqual(self.look(1020.0), 0)
        self.assertEqual(self.sent, [])
        # notify off keeps today's rule: nothing read, nothing filtered, every key counted as gone
        wanted = unittest.mock.Mock(wraps=tracker.notify_wanted)
        self.patch(tracker, "notify_wanted", wanted)
        self.config({"notify": False})
        n1 = self.needs.call_count
        self.blocked[sid(3)] = self.prompt(since=1030.0)
        self.assertEqual(self.look(1040.0), 0)
        self.assertEqual(self.needs.call_count, n1)
        self.assertEqual(wanted.call_count, 0)
        self.assertLessEqual(set(self.state["first"]), set(self.state["gone"]))

    def test_muted_and_kind_off_is_counted_once(self):
        self.config({"notify_kinds": {"prompt": False, "question": True},
                     "notify_mute": {"areas": [], "sessions": [SID_M]}})
        wanted = unittest.mock.Mock(wraps=tracker.notify_wanted)
        self.patch(tracker, "notify_wanted", wanted)
        self.blocked = {SID_M: self.prompt()}
        self.assertEqual(self.look(1010.0), 0)
        self.assertEqual(wanted.call_count, 1)
        self.assertEqual(self.state["sent"], {(SID_M, 1)})
        self.assertEqual(self.look(1020.0), 0)
        self.assertEqual(wanted.call_count, 1)

    def test_a_config_from_before_notifies_as_today(self):
        self.config(OLD)
        collect = unittest.mock.Mock(wraps=tracker.collect)
        self.patch(tracker, "collect", collect)
        self.fresh()
        self.blocked = {sid(1): self.prompt(cwd=ALPHA), sid(2): self.question(cwd=ALPHA),
                        sid(3): self.prompt(), sid(4): self.question(),
                        sid(5): self.prompt(host="wsl", cwd=BUERO), sid(6): self.question(host="wsl", cwd=BUERO),
                        sid(7): self.prompt(host="wsl", cwd=WSL_OTHER),
                        sid(8): self.question(host="wsl", cwd=WSL_OTHER)}
        self.assertEqual(self.look(1010.0), 8)
        self.assertEqual(self.sent, [sid(n) for n in range(1, 9)])
        self.assertEqual(collect.call_count, 0)

    def test_the_defaults_file_notifies_like_an_empty_config(self):
        obj, problem = tracker.config_defaults()
        self.assertEqual(problem, "")
        self.assertIs(tracker_web.notify_switch(obj), True)
        self.assertEqual(tracker_web.notify_on(obj), tracker_web.notify_on({}))
        self.assertEqual(tracker_web.notify_after(obj), tracker_web.notify_after({}))
        self.assertEqual(tracker_web.notify_after({}), 5)
        for cfg in (obj, {}):
            with self.subTest(defaults=cfg is obj):
                self.config(cfg)
                self.state, self.sent = {}, []
                self.fresh()
                self.blocked = {sid(1): self.prompt(), sid(2): self.question()}
                self.assertEqual(self.look(1010.0), 2)
                self.assertEqual(self.sent, [sid(1), sid(2)])

    def test_a_filter_error_sends_the_due_list_and_is_logged(self):
        self.config({"notify_mute": {"areas": [], "sessions": [SID_M]}})
        self.patch(tracker, "notify_wanted", unittest.mock.Mock(side_effect=RuntimeError(MARK)))
        self.blocked = {SID_M: self.prompt(), sid(1): self.prompt()}
        self.assertEqual(self.look(1010.0), 2)
        self.assertEqual(self.sent, [SID_M, sid(1)])
        self.assertEqual(len([line for line in self.log().splitlines()
                              if line.endswith("notifications: filter error: RuntimeError")]), 1, self.log())
        self.assertNotIn(MARK.lower(), self.log().lower())
        self.assertEqual(self.scheme.call_count, 1)


# ---------------------------------------------------------------- Task 3: /clear end to end, the next look

class ClearNotify(NotifyCase):
    fake_needs = False   # real event lines and status files, read by the real needs_you and collect

    def test_a_muted_row_stays_silent_after_clear_and_unmute_lifts_it(self):
        # 1. one session (FIRST) in pid 66, every pid counted as running
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        real = tracker.live_sessions

        def alive(alive=None, wsl=None, **kw):
            return real(lambda p, t: True, wsl, **kw)
        self.patch(tracker, "live_sessions", alive)
        self.events(start(FIRST, 0, pid=66, cwd=self.proj))
        self.status(66, FIRST, status="idle")
        cfile = tracker.shared_path("tracker-config.json")

        # 2. its row is muted through the page's route
        mute = object.__new__(tracker_web.Handler)._set_mute
        self.assertEqual(mute(json.dumps({"session": FIRST, "muted": True}).encode()),
                         (200, {"ok": True, "message": "Session muted: no notifications for it."}))
        self.assertEqual(read_json(cfile)["notify_mute"]["sessions"], [FIRST])

        # 3. /clear: the row now shows AFTER, blocked on a prompt; no page refresh and no notifier collect since
        self.events(end(FIRST, 5, reason="clear", pid=66), start(AFTER, 5, pid=66, source="clear", cwd=self.proj))
        t1 = MS + 6 * 60000
        self.status(66, AFTER, status="waiting", waitingFor="approve Bash", statusUpdatedAt=t1)
        tracker._alias, tracker._prev = {}, {}

        # 4. the next look holds it back at once
        self.assertEqual(self.look(t1 / 1000 + 10), 0)
        self.assertEqual(self.sent, [])
        self.assertEqual(tracker._prev, {AFTER: [FIRST]})
        self.assertIn((AFTER, 66), self.state["sent"])

        # 5. unmute the row (by its new id): both ids leave notify_mute
        self.assertEqual(mute(json.dumps({"session": AFTER, "muted": False}).encode()),
                         (200, {"ok": True, "message": "Session unmuted."}))
        self.assertEqual(read_json(cfile)["notify_mute"]["sessions"], [])

        # 6. the same blocking is not replayed
        self.assertEqual(self.look(t1 / 1000 + 20), 0)

        # 7. the next blocking is shown once
        t2 = MS + 8 * 60000
        self.status(66, AFTER, status="waiting", waitingFor="approve Write", statusUpdatedAt=t2)
        self.assertEqual(self.look(t2 / 1000 + 10), 1)
        self.assertEqual(self.sent, [AFTER])


class Look(NotifyCase):
    def test_a_config_change_counts_at_the_next_look(self):
        self.config({})
        self.blocked = {sid(1): self.prompt(since=1000.0)}
        self.assertEqual(self.look(1010.0), 1)
        self.config({"notify_kinds": {"prompt": False, "question": True}})
        self.blocked[sid(2)] = self.prompt(since=1020.0)
        self.assertEqual(self.look(1030.0), 0)
        self.config({})
        self.blocked[sid(3)] = self.prompt(since=1040.0)
        self.assertEqual(self.look(1050.0), 1)
        self.config({"notify_mute": {"areas": [{"env": "windows", "name": ""}], "sessions": []}})
        self.blocked[sid(4)] = self.prompt(since=1060.0)
        self.assertEqual(self.look(1070.0), 0)
        self.assertEqual(self.sent, [sid(1), sid(3)])

    def test_the_clear_refresh_runs_only_when_needed_and_its_failure_is_logged(self):
        collect = unittest.mock.Mock(wraps=tracker.collect)
        self.patch(tracker, "collect", collect)
        self.config({})
        self.blocked = {sid(1): self.prompt(since=1000.0)}
        self.assertEqual(self.look(1010.0), 1)
        self.assertEqual(collect.call_count, 0)   # no session muted
        self.config({"notify_mute": {"areas": [], "sessions": [SID_M]}})
        self.blocked[SID_M] = self.prompt(since=1020.0)
        self.assertEqual(self.look(1030.0), 0)
        self.assertEqual(collect.call_count, 0)   # every due entry filtered: nothing to refresh for
        self.blocked[sid(2)] = self.prompt(since=1040.0)
        self.assertEqual(self.look(1050.0), 1)
        self.assertEqual(collect.call_count, 1)   # an entry survived while a session is muted
        self.assertEqual(collect.call_args, unittest.mock.call(show_all=True, wsl=False))
        self.patch(tracker, "collect", unittest.mock.Mock(side_effect=RuntimeError(MARK)))
        self.blocked[sid(3)] = self.prompt(since=1060.0)
        self.assertEqual(self.look(1070.0), 1)
        self.assertEqual(self.sent, [sid(1), sid(2), sid(3)])
        self.assertEqual(len([line for line in self.log().splitlines()
                              if line.endswith("notifications: /clear ids not refreshed: RuntimeError")]), 1,
                         self.log())
        self.assertNotIn(MARK.lower(), self.log().lower())


if __name__ == "__main__":
    unittest.main()
