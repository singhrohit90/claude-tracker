"""The page server's update routes, the restart after an update, and updates of a real page server run from a made-up
clone of this code (the last class: processes of their own, with their own home folder)."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import tempfile
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import types
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_update as u  # noqa: E402
import tracker_update_helper as h  # noqa: E402
import tracker_web as web  # noqa: E402
from update_fixtures import Repo, git, put, read  # noqa: E402

ROOT = os.path.dirname(HERE)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(port, path, body=None, token=None, headers=None, timeout=60):
    """(status, answer) of one request."""
    head = dict(headers or {})
    if token:
        head["X-Tracker-Token"] = token
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=head,
                                 method="GET" if body is None else "POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            raw, code = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, raw.decode("utf-8", "replace")


class Routes(Repo):
    """A Server of this process on a made-up clone."""

    def setUp(self):
        super().setUp()
        self.port = free_port()
        patch = unittest.mock.patch.object(web, "PORT", self.port)
        patch.start()
        self.addCleanup(patch.stop)
        self.up = self.updater()
        web.UPDATES = self.up
        self.addCleanup(setattr, web, "UPDATES", None)
        self.server = web.Server(("127.0.0.1", self.port), web.Handler)
        self.served = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.served.start()
        self.addCleanup(self.close)
        # the helper is its own test (test_update.Helper): here no process waits for a server that never restarts
        self.specs = []
        helper = unittest.mock.patch.object(u, "start_helper", lambda spec: self.specs.append(spec) or self.root)
        helper.start()
        self.addCleanup(helper.stop)

    def close(self):
        self.wait(lambda: not self.up.updating or getattr(self.server, "restart", False))
        self.server.shutdown()
        self.server.server_close()
        self.served.join(10)
        web._FROZEN.clear()
        if getattr(self.server, "restart", False):
            web.release_jobs()

    def wait(self, ready, limit=60):
        end = time.monotonic() + limit
        while not ready():
            self.assertLess(time.monotonic(), end, "timed out")
            time.sleep(0.02)

    def press(self, do, **kw):
        kw.setdefault("token", web.TOKEN)
        return call(self.port, "/api/update", {"do": do} if isinstance(do, str) else do, **kw)

    def view(self):
        return call(self.port, "/api/status?wsl=0", token=web.TOKEN)[1]["update"]

    def updated(self):
        self.wait(lambda: getattr(self.server, "restart", False))
        self.served.join(30)
        self.assertFalse(self.served.is_alive(), "the server was not shut down")

    def test_check_now_and_later(self):
        self.release()
        self.assertIsNone(self.view()["offer"])
        code, answer = self.press("check")
        self.assertEqual((code, answer["ok"], answer["update"]["offer"]["tag"]), (200, True, "v1.1.0"))
        self.assertEqual(self.view()["offer"]["later"], False)
        self.assertEqual(self.press("later")[0], 200)
        self.assertTrue(self.view()["offer"]["later"])
        self.assertEqual(self.head(), self.old)

    def test_later_while_an_update_holds_the_lock_is_not_ok(self):
        self.release()
        self.press("check")
        with u.update_lock():
            code, answer = self.press("later")
        self.assertEqual((code, answer["ok"]), (409, False), answer)
        self.assertIn("update is already running", answer["message"])
        self.assertFalse(self.view()["offer"]["later"])

    def test_a_diff_that_starts_while_update_now_is_pressed(self):
        self.release()
        self.press("check")
        self.addCleanup(web._runs.clear)

        def hold():   # the diff reserves its folder between the checks of the press and its start
            web._runs["folder"] = None
            return None
        with unittest.mock.patch.object(web, "hold_jobs", hold):
            code, answer = self.press("now")
        self.assertEqual((code, answer["ok"]), (409, False), answer)
        self.assertEqual((self.up.updating, self.head()), ("", self.old))
        self.assertTrue(web.BACKUP_LOCK.acquire(blocking=False))
        web.BACKUP_LOCK.release()

    def test_update_now_pressed_while_a_diff_is_starting(self):
        for host in ("win", "wsl"):
            with self.subTest(host):
                def installed(*a):
                    self.up.updating = "v1.1.0"   # Update now got in after the diff's first look
                    return True
                started = []
                with unittest.mock.patch.object(web, "row_of", lambda body: ("/made/up", host)), \
                        unittest.mock.patch.object(web.t, "wsl_config", lambda: {"distro": "d", "user": "u"}), \
                        unittest.mock.patch.object(web, "local_dir", lambda *a: self.root), \
                        unittest.mock.patch.object(web, "_checked", lambda d: (d, "")), \
                        unittest.mock.patch.object(web, "diff_command", lambda: "made-up-diff"), \
                        unittest.mock.patch.object(web, "diff_installed", installed), \
                        unittest.mock.patch.object(web, "repos_of", lambda d: [""]), \
                        unittest.mock.patch.object(web, "win_argv", lambda cmd: ["made-up-diff"]), \
                        unittest.mock.patch.object(web, "_plan", lambda *a: None), \
                        unittest.mock.patch.object(web, "_plan_says", lambda p: ("go", "ok")), \
                        unittest.mock.patch.object(web.shutil, "which", lambda n: "wt"), \
                        unittest.mock.patch.object(web.subprocess, "Popen",
                                                   lambda *a, **kw: started.append(a) or unittest.mock.MagicMock()), \
                        unittest.mock.patch.object(web.threading.Thread, "start", lambda self: None):
                    got = web.show_diff({})
                self.up.updating = ""
                web._runs.clear()
                self.assertEqual((got, started), ((False, web.UPDATE_BUSY["error"]), []))

    def half(self, **release):
        """The new files are there and the update to them did not finish."""
        commit = self.release(**release)
        git(self.clone, "fetch", "-q", "origin", "main")
        git(self.clone, "merge", "-q", "--ff-only", commit)
        u.write_state({"step": "failed", "tag": "v1.1.0", "from": self.old, "to": commit, "url": "u", "told": False,
                       "left": "new", "merged": True, "fails_before": []})
        return commit

    def test_finish_update(self):
        commit = self.half()
        code, answer = self.press("now")
        self.assertEqual((code, answer["ok"]), (200, True), answer)
        self.updated()
        self.assertEqual((self.head(), u.read_state()["step"]), (commit, "restart"))
        spec, = self.specs
        self.assertEqual((spec["from"], spec["to"]), (self.old, commit))

    def test_finish_update_that_fails_goes_back_and_restarts_on_those_files(self):
        self.up.started = self.half(selftest=["FAIL  broken now"])   # this server's code is the new one
        self.assertEqual(self.press("now")[0], 200)
        self.updated()
        self.assertEqual((self.head(), u.read_state()["step"]), (self.old, "failed"))
        self.assertIsNone(self.up.offer)

    def test_finishing_that_fails_under_the_old_code_without_a_way_back_keeps_the_old_page(self):
        self.half(selftest=["FAIL  broken now"])   # the files came after this server started
        real = h.git

        def refused(clone, *args, **kw):
            if args[0] == "reset" and "--keep" in args:
                return subprocess.CompletedProcess(args, 1, "", "error: held")
            return real(clone, *args, **kw)
        with unittest.mock.patch.object(h, "git", refused):
            self.assertEqual(self.press("now")[0], 200)
            self.wait(lambda: not self.up.updating)
        self.assertIn("page", web._FROZEN)
        self.assertFalse(getattr(self.server, "restart", False))

    def test_finishing_that_goes_back_to_the_running_code_needs_no_restart(self):
        self.half(selftest=["FAIL  broken now"])
        self.assertEqual(self.press("now")[0], 200)
        self.wait(lambda: not self.up.updating)
        self.assertEqual((self.head(), web._FROZEN, getattr(self.server, "restart", False)), (self.old, {}, False))

    def test_a_refused_finish_after_the_clone_was_switched_does_not_restart(self):
        self.up.started = self.half()   # this server's code is the new one
        self.press("check")
        git(self.clone, "reset", "-q", "--hard", self.old)
        self.assertEqual(self.press("now")[0], 200)
        self.wait(lambda: not self.up.updating or getattr(self.server, "restart", False))
        self.assertFalse(getattr(self.server, "restart", False))

    def unwritable_end(self):
        """The state takes the steps, not how the update ended."""
        real = u.write_state

        def write(data):
            if data.get("step") in ("done", "restart", "failed"):
                raise PermissionError("held")
            real(data)
        return unittest.mock.patch.object(u, "write_state", write)

    def test_going_back_restarts_also_when_the_state_cannot_be_written(self):
        self.up.started = self.half(selftest=["FAIL  broken now"])
        with self.unwritable_end():
            self.assertEqual(self.press("now")[0], 200)
            self.updated()
        self.assertEqual(self.head(), self.old)

    def test_a_failure_that_cannot_be_written_is_still_said(self):
        self.release(install=1)
        with self.unwritable_end():
            self.assertEqual(self.press("now")[0], 200)
            self.wait(lambda: not self.up.updating)
        self.assertIn("install failed", self.view()["failed"]["reason"])
        self.assertEqual(self.press("later")[0], 200)
        self.assertIsNone(self.view()["failed"])

    def test_an_update_thread_that_does_not_start_leaves_nothing_taken(self):
        self.release()
        self.press("check")

        def no_thread(*a, **kw):
            raise RuntimeError("can't start new thread")
        with unittest.mock.patch.object(web, "threading", types.SimpleNamespace(Thread=no_thread)):
            code, answer = self.press("now")
        self.assertEqual((code, answer["ok"]), (409, False), answer)
        self.assertEqual(self.up.updating, "")
        self.assertTrue(web.BACKUP_LOCK.acquire(blocking=False))
        web.BACKUP_LOCK.release()
        self.assertIsNone(web.hold_jobs())
        web.release_jobs()

    def test_update_now_restarts_the_server(self):
        commit = self.release()
        self.press("check")
        code, answer = self.press("now")
        self.assertEqual((code, answer["ok"], answer["update"]["updating"]), (200, True, "v1.1.0"), answer)
        self.updated()
        self.assertEqual(self.head(), commit)
        s = u.read_state()
        self.assertEqual((s["step"], s["tag"]), ("restart", "v1.1.0"))
        spec, = self.specs
        self.assertEqual((spec["old_run"], spec["old_pid"], spec["port"], spec["wait"], spec["from"], spec["to"]),
                         (web.RUN, os.getpid(), self.port, 60, self.old, commit))

    def test_update_now_looks_first_when_nothing_is_known(self):
        commit = self.release()
        self.assertEqual(self.press("now")[0], 200)
        self.updated()
        self.assertEqual(self.head(), commit)

    def test_a_failed_update_leaves_the_server_running(self):
        self.release(install=1)
        self.assertEqual(self.press("now")[0], 200)
        self.wait(lambda: not self.up.updating)
        view = self.view()
        self.assertIn("install failed", view["failed"]["reason"])
        self.assertEqual((self.head(), getattr(self.server, "restart", False), web._FROZEN), (self.old, False, {}))
        self.assertIsNone(web.hold_jobs())   # Restart and moves work again
        web.release_jobs()
        self.assertTrue(web.BACKUP_LOCK.acquire(blocking=False))
        web.BACKUP_LOCK.release()

    def test_files_that_could_not_be_put_back_leave_the_old_page(self):
        self.release(install=1)
        self.press("check")
        with unittest.mock.patch.object(h, "go_back", lambda *a: ("the files could not be put back", None)):
            self.assertEqual(self.press("now")[0], 200)
            self.wait(lambda: not self.up.updating)
        self.assertIn("page", web._FROZEN)
        web._FROZEN.clear()

    def test_while_updating_nothing_else_starts(self):
        self.release()
        self.press("check")
        gate, reached = threading.Event(), threading.Event()
        real = h.set_up

        def set_up(*a):
            reached.set()
            gate.wait(30)
            return real(*a)
        with unittest.mock.patch.object(h, "set_up", set_up):
            page = call(self.port, "/")[1]
            self.assertEqual(self.press("now")[0], 200)
            try:
                self.assertTrue(reached.wait(30))
                # the page of the run that is going on, not the one just merged
                put(os.path.join(self.clone, "tracker_page.html"), "new")
                self.assertEqual(len(call(self.port, "/")[1]), len(page))
                self.assertEqual(self.view()["updating"], "v1.1.0")
                for path in ("/api/restart", "/api/stop"):
                    self.assertEqual(call(self.port, path, {}, token=web.TOKEN),
                                     (409, web.UPDATE_BUSY), path)
                self.assertEqual(self.press("now")[0], 409)
                code, answer = call(self.port, "/api/diff", {"id": "x"}, token=web.TOKEN)
                self.assertEqual((code, answer["message"]), (400, web.UPDATE_BUSY["error"]))
                self.assertFalse(web.BACKUP_LOCK.acquire(blocking=False))
            finally:
                gate.set()
            self.updated()

    def test_busy_waits(self):
        self.release()
        self.press("check")

        def refused(part):
            code, answer = self.press("now")
            self.assertEqual((code, answer["ok"]), (409, False), answer)
            self.assertIn(part, answer["message"])
            self.assertEqual((self.head(), self.up.updating, self.steps()), (self.old, "", []))

        with unittest.mock.patch.object(web, "_runs", {"x": object()}):
            refused("diff")
        with unittest.mock.patch.object(web.MOVING, "hold", lambda: False):
            refused("being moved")
        with web.BACKUP_LOCK:
            refused("backup")
        # nothing was left held
        self.assertIsNone(web.hold_jobs())
        web.release_jobs()

    def test_a_copy_that_may_not_update_says_why(self):
        self.release()
        git(self.clone, "switch", "-q", "-c", "mine")
        self.press("check")
        code, answer = self.press("now")
        self.assertEqual(code, 409)
        self.assertIn("on branch mine", answer["message"])
        git(self.clone, "switch", "-q", "main")
        self.assertEqual(self.press("now")[0], 200)   # put right since the look
        self.updated()

    def test_a_release_that_breaks_the_link_wants_a_second_press(self):
        commit = self.release(files={"link-version": "2\n"})
        self.press("check")
        self.assertTrue(self.view()["offer"]["breaks"])
        code, answer = self.press("now")
        self.assertEqual((code, answer["confirm"], self.head()), (409, True, self.old))
        self.assertIn("Update all your computers together", answer["message"])
        self.assertEqual(self.press("now-all")[0], 200)
        self.updated()
        self.assertEqual(self.head(), commit)

    def test_only_the_words_the_page_knows(self):
        self.release()
        for body in (b"", b"[", b"[" * 5000, [1], {}, {"do": "NOW"}, {"do": ["now"]}, {"do": "now", "tag": "v9.9.9"},
                     {"url": "https://example.invalid"}):
            self.assertEqual(self.press(body if not isinstance(body, str) else body)[0], 400, body)
        self.assertEqual((self.head(), self.up.checked), (self.old, ""))

    def test_only_this_computers_own_page(self):
        self.release()
        self.up.check(manual=True)
        self.assertEqual(self.press("now", token="wrong")[0], 403)
        self.assertEqual(self.press("now", token=None)[0], 403)
        self.assertEqual(self.press("now", headers={"Host": "evil.example"})[0], 403)
        for headers, token in (({}, None), ({}, "wrong"), ({"Host": "evil.example"}, web.TOKEN)):
            code, answer = call(self.port, "/api/status?wsl=0", token=token, headers=headers)
            self.assertNotIn("update", answer if isinstance(answer, dict) else {})
        with unittest.mock.patch.object(web, "HUB_ON", True), \
                unittest.mock.patch.object(web.Handler, "_client_ip", lambda self: "192.0.2.7"):
            self.assertEqual(self.press("now")[0], 403)
            self.assertEqual(self.press("check")[0], 403)
            self.assertEqual(call(self.port, "/api/status", token=web.TOKEN)[0], 403)
        for text in (json.dumps(web.all_answer()), json.dumps(web.setup_state(False))):
            self.assertNotIn("v1.1.0", text)
        self.assertEqual((self.head(), self.up.updating), (self.old, ""))


    def test_a_merge_that_left_new_files_keeps_the_old_page(self):
        self.release(files={"notes.txt": "two\n"})
        self.press("check")
        real = h.git

        def git_that_dies(clone, *args, **kw):
            if args[0] == "merge" and "--ff-only" in args:
                put(os.path.join(clone, "notes.txt"), "half\n")
                return subprocess.CompletedProcess(args, -1, "", "git did not run: TimeoutExpired")
            return real(clone, *args, **kw)
        with unittest.mock.patch.object(h, "git", git_that_dies):
            self.press("now")
            self.wait(lambda: not self.up.updating)
        self.assertEqual(self.head(), self.old)
        self.assertIn("page", web._FROZEN)
        self.assertIn("mixed", u.read_state()["reason"])


class Start(Repo):
    def test_a_starting_server_offers_to_finish_without_looking(self):
        stop = threading.Event()
        stop.set()
        self.addCleanup(setattr, web, "UPDATES", None)
        with unittest.mock.patch.object(u, "unfinished", lambda clone, link: {"tag": "v1.1.0"}), \
                unittest.mock.patch.dict(os.environ, {"TRACKER_UPDATE_CHECK": "off"}):
            web.start_updates(stop)
        self.assertEqual(web.UPDATES.offer, {"tag": "v1.1.0"})


class RestartPath(unittest.TestCase):
    def test_the_new_server_is_started_through_the_updaters_popen(self):
        """_serve hands restart_self the popen that tells the helper the new process."""
        source = read(os.path.join(ROOT, "tracker_web.py"))
        self.assertIn("restart_self(popen=UPDATES.restarting())", source)

    def test_the_helper_learns_the_new_process(self):
        with unittest.mock.patch.object(u, "link_here", lambda clone: 1):
            up = u.Updater("x", "v1.0.0")
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            up.helper_dir = d
            proc = unittest.mock.Mock(pid=4321)
            self.assertIs(up.restarting(popen=lambda *a, **k: proc)("cmd"), proc)
            self.assertEqual(read(os.path.join(d, h.PID_FILE)), "4321")


CHILD = '''import json, os, sys
sys.path.insert(0, sys.argv[1])
import tracker_update as u
u.NEW_SERVER_WAIT = int(sys.argv[2])
answer = json.loads(sys.argv[3])
u.latest = lambda owner, repo: answer
u.LOOK_FIRST = 3600
import tracker_web
sys.exit(tracker_web.serve(["--no-browser"]))
'''

BROKEN = "raise RuntimeError('a release that does not load')\n"

# a release whose install and selftest pass, and whose server does not start
NO_SERVER = '''import sys
if sys.argv[1] == "serve":
    raise RuntimeError("does not start")
'''


class EndToEnd(Repo):
    """A real page server from a clone holding this code, updated by pressing its own button."""

    def setUp(self):
        super().setUp()
        names = [os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "*.html"))]
        names += ["link-version", "notify.ps1", "tracker-config.default.json", "CHANGELOG.md", "docs/session-rules.md"]
        names += ["commands/" + n for n in os.listdir(os.path.join(ROOT, "commands"))]
        os.remove(os.path.join(self.maker, "tracker.py"))
        for name in names:
            target = os.path.join(self.maker, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, name), target)
        self.modules = [n for n in names if n.startswith("tracker") and n.endswith(".py")]
        self.commit("v1.0.1", stub=False)
        git(self.maker, "push", "-q", "origin", "main")
        git(self.clone, "pull", "-q", "origin", "main")
        self.old = self.head()
        self.port = free_port()
        user = os.path.join(self.root, "user")
        os.makedirs(os.path.join(user, ".claude"))
        self.env = dict(os.environ, TRACKER_HOME=self.home, TRACKER_PORT=str(self.port), USERPROFILE=user, HOME=user,
                        TRACKER_BACKUP=os.path.join(self.root, "backup"), TRACKER_UPDATE_CHECK="off",
                        APPDATA=os.path.join(user, "roaming"), LOCALAPPDATA=os.path.join(user, "local"))
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.child = None
        self.addCleanup(self.stop_servers)
        self.addCleanup(self.stop_helpers)   # runs first: a helper could start a server again

    def start(self, wait=8):
        with open(os.path.join(self.root, "server.log"), "w") as log:
            self.child = subprocess.Popen([sys.executable, "-c", CHILD, self.clone, str(wait),
                                           json.dumps(self.answer)], env=self.env, stdout=log, stderr=log,
                                          stdin=subprocess.DEVNULL)
        self.run_id = self.wait(lambda: h.ping(self.port), "the server did not start")
        page = call(self.port, "/")[1]
        self.token = re.search(r'TOKEN="([^"]+)"', page).group(1)

    def stop_helpers(self):
        """The helpers of this test's clone that still wait, and the server each one watches."""
        for folder in glob.glob(os.path.join(tempfile.gettempdir(), "tracker-update-*")):
            try:
                spec = json.loads(read(os.path.join(folder, "spec.json")))
                if spec["clone"] != self.clone:
                    continue
                new = int(read(os.path.join(folder, h.PID_FILE)))
            except (OSError, ValueError, KeyError):
                continue
            with contextlib.suppress(OSError):
                os.remove(spec["state"])   # the helper ends when its state is gone
            end = time.monotonic() + 30
            while os.path.exists(folder) and time.monotonic() < end:
                time.sleep(0.2)
            h.stop(new)

    def stop_servers(self):
        """The server this test started, and what came after it (only those answering on this test's port)."""
        if h.ping(self.port):
            try:
                page = call(self.port, "/", timeout=10)[1]
                token = re.search(r'TOKEN="([^"]+)"', page).group(1)
                call(self.port, "/api/stop", {}, token=token, timeout=10)
            except (OSError, AttributeError):
                pass
        if self.child and self.child.poll() is None:
            try:
                self.child.wait(30)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait(30)
        end = time.monotonic() + 30
        while h.ping(self.port) and time.monotonic() < end:
            time.sleep(0.2)

    def wait(self, ready, message, limit=240):
        end = time.monotonic() + limit
        while True:
            got = ready()
            if got:
                return got
            if time.monotonic() >= end:   # the logs are read only now: a read can meet a write (Windows)
                self.fail(message + "\n" + self.logs())
            time.sleep(0.2)

    def logs(self):
        out = []
        for name in (os.path.join(self.root, "server.log"), os.path.join(self.home, "tracker.log"),
                     os.path.join(self.home, "restart.log"), u.state_path()):
            if not os.path.isfile(name):
                continue
            try:
                text = read(name)[-3000:]
            except OSError as e:
                text = f"cannot be read: {e}"
            out.append(f"--- {os.path.basename(name)}\n" + text)
        out.append("data folder: " + ", ".join(sorted(os.listdir(self.home))))
        return "\n".join(out)

    def publish(self, files):
        for name, text in files.items():
            put(os.path.join(self.maker, name), text)
        commit = self.release(stub=False)
        return commit

    def press(self):
        code, answer = call(self.port, "/api/update", {"do": "now"}, token=self.token)
        self.assertEqual(code, 200, answer)

    def state(self, *steps):
        return self.wait(lambda: u.read_state().get("step") in steps and u.read_state(), f"no step {steps}")

    def helpers_gone(self):
        spec = u.read_state()
        self.wait(lambda: not h.alive(spec.get("helper")), "the helper is still there", 60)

    def test_the_update_command_of_tracker_py(self):
        git(self.clone, "config", "remote.origin.url", self.origin)   # no address on GitHub: nothing is asked
        r = subprocess.run([sys.executable, os.path.join(self.clone, "tracker.py"), "update"], env=self.env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no address on github.com", r.stdout)

    def test_a_good_release_restarts_into_the_new_version(self):
        commit = self.publish({"notes.txt": "two\n"})
        self.start(wait=60)
        self.press()
        self.state("done", "failed")
        new = self.wait(lambda: h.ping(self.port) not in ("", self.run_id) and h.ping(self.port), "no new server")
        self.assertTrue(new)
        self.assertEqual((u.read_state()["step"], self.head()), ("done", commit), self.logs())
        page = call(self.port, "/")[1]
        token = re.search(r'TOKEN="([^"]+)"', page).group(1)
        view = call(self.port, "/api/status?wsl=0", token=token)[1]["update"]
        self.assertEqual((view["done"], view["failed"]), ("v1.1.0", None))

    def test_a_release_that_does_not_load_leaves_the_old_server_running(self):
        self.publish({name: BROKEN for name in self.modules})
        self.start()
        self.press()
        s = self.state("failed")
        self.assertIn("The version from before is in place.", s["reason"], self.logs())
        self.assertEqual((self.head(), self.status()), (self.old, ""))
        self.assertEqual(h.ping(self.port), self.run_id)
        self.assertEqual(call(self.port, "/api/status?wsl=0", token=self.token)[0], 200)

    def test_a_new_server_that_does_not_start_is_undone_by_the_helper(self):
        files = {name: BROKEN for name in self.modules}
        files["tracker.py"] = NO_SERVER
        self.publish(files)
        self.start()
        self.press()
        s = self.state("failed")
        self.assertIn("did not start within", s["reason"], self.logs())
        new = self.wait(lambda: h.ping(self.port) not in ("", self.run_id) and h.ping(self.port),
                        "the old version was not started again")
        self.assertTrue(new)
        self.assertEqual((self.head(), self.status()), (self.old, ""))
        page = call(self.port, "/")[1]
        token = re.search(r'TOKEN="([^"]+)"', page).group(1)
        view = call(self.port, "/api/status?wsl=0", token=token)[1]["update"]
        self.assertIn("did not start within", view["failed"]["reason"])


if __name__ == "__main__":
    unittest.main()
