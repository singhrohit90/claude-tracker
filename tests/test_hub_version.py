"""The running version ("v2.0.1 build 14 (abc1234)"): how it is worked out, where the pages show it, and that a hub and
a sender one version apart still work together.
Run: python -m unittest discover -s tests -p "test_hub_version.py"

The mixed-version tests take the older code from this repository's own history (git archive) into a temp folder and run
it as a second process over 127.0.0.1. Every file is in a temp folder; no test binds 0.0.0.0, uses the default port or
reads the real ~/.claude.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import backup_fixtures as bf  # noqa: E402
import test_page_all as merged  # noqa: E402
import test_page_hubs as main  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_snapshot as ts  # noqa: E402
import tracker_web  # noqa: E402

OLDER = ("bbc9d66", "fb6e9f5")   # the two versions of main before the running version was shown
NEW = "v2.0.1 build 14 (abc1234)"
CHANGES = "# Changelog\n\n## Unreleased\n- x\n\n## v1.2.3 (2026-01-01)\n"

HUB_PROCESS = r"""
import json, sys, threading
sys.path.insert(0, sys.argv[1])
import tracker_hub as th, tracker_web
tracker_web.Handler._client_ip = lambda handler: "192.0.2.10"
tracker_web.HUB_ON = True
srv = tracker_web.Server(("127.0.0.1", 0), tracker_web.Handler)
tracker_web.PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
print(json.dumps({"port": tracker_web.PORT}), flush=True)
for line in sys.stdin:
    what, arg = json.loads(line)
    if what == "add":
        out = th.add_machine(arg)[0]
    else:
        out = [[b["label"], b["version"], len(b["rows"])] for b in tracker_web.HUB.view()]
    print(json.dumps(out), flush=True)
"""

# Two checks: a full push, then (the hub holds it now) a heartbeat. Prints what each was answered.
SENDER_PROCESS = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import tracker, tracker_push as tp, tracker_snapshot as ts
tracker.ensure_machine()
snap = {"groups": {"parked": [{"kind": "session", "id": "s1", "name": "made-up session"}]}, "areas": []}
doc, digest, problem = ts.make_doc(snap, {})
sent, post = [], tp.post
def send(*a, **kw):
    answer = post(*a, **kw)
    sent.append(answer[0])
    return answer
hubs = [{"url": sys.argv[2], "host": "127.0.0.1", "token": sys.argv[3]}]
state, lines = tp.PushState(), []
for n in range(2):
    [r] = tp.check_now(state, lambda: (doc, digest, problem), hubs, send=send)
    lines.append([r["ok"], r["line"]])
print(json.dumps({"version": doc["version"], "lines": lines, "sent": sent}))
"""


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tracker-version-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts):
        p = os.path.join(self.tmp, *parts)
        os.makedirs(p, exist_ok=True)
        return p


@unittest.skipUnless(shutil.which("git"), "git not installed")
class RunningVersion(Temp):
    def repo(self, tag=None, after=0):
        d = self.path("copy")
        with open(os.path.join(d, "CHANGELOG.md"), "w", encoding="utf-8") as f:
            f.write(CHANGES)
        bf.run_git("init", "-q", d)
        bf.run_git("add", "CHANGELOG.md", cwd=d)
        self.commit(d, "first")
        if tag:
            bf.run_git("-c", "tag.gpgSign=false", "tag", tag, cwd=d)
        for n in range(after):
            self.commit(d, f"later {n}")
        return d

    def commit(self, d, message):
        bf.run_git("-c", "commit.gpgSign=false", "commit", "-q", "--no-verify", "--allow-empty", "-m", message, cwd=d)

    def head(self, d):
        return bf.run_git("rev-parse", "--short=7", "HEAD", cwd=d).strip()

    def test_the_release_tag_the_commits_since_it_and_the_commit(self):
        d = self.repo("v9.8.7", after=2)
        self.assertEqual(ts.running_version(d), f"v9.8.7 build 2 ({self.head(d)})")

    def test_on_the_tag_itself_the_build_is_0(self):
        d = self.repo("v9.8.7")
        self.assertEqual(ts.running_version(d), f"v9.8.7 build 0 ({self.head(d)})")

    def test_without_a_release_tag_the_changelog_and_the_commit(self):
        d = self.repo("not-a-release", after=1)
        self.assertEqual(ts.running_version(d), f"v1.2.3+unreleased ({self.head(d)})")

    def test_a_copy_that_is_no_checkout_is_not_named_after_the_repository_around_it(self):
        inner = os.path.join(self.repo("v9.8.7"), "unzipped")
        os.makedirs(inner)
        shutil.copy(os.path.join(os.path.dirname(inner), "CHANGELOG.md"), inner)
        self.assertEqual(ts.running_version(inner), "v1.2.3+unreleased")

    def test_without_a_working_git_the_changelog_alone(self):
        d = self.repo("v9.8.7")
        for why in (FileNotFoundError("git"), subprocess.TimeoutExpired("git", 5)):
            with unittest.mock.patch.object(ts.subprocess, "run", side_effect=why):
                self.assertEqual(ts.running_version(d), "v1.2.3+unreleased", why)
        refused = subprocess.CompletedProcess([], 128, b"", b"fatal: detected dubious ownership")
        with unittest.mock.patch.object(ts.subprocess, "run", return_value=refused):
            self.assertEqual(ts.running_version(d), "v1.2.3+unreleased")

    def test_it_stays_that_of_the_start_when_the_files_change_later(self):
        d = self.repo("v9.8.7")
        with unittest.mock.patch.object(ts, "_HERE", d), unittest.mock.patch.dict(ts._version_cache, clear=True):
            first = ts.tracker_version()
            self.commit(d, "pulled while running")
            self.assertEqual(ts.tracker_version(), first)
            self.assertNotEqual(ts.running_version(d), first)

    def test_git_opens_no_console_window_and_reads_no_input(self):
        seen = {}

        def run(args, **kw):
            seen.update(kw)
            return subprocess.CompletedProcess(args, 0, b"v9.8.7-3-gabc1234\n", b"")
        d = self.repo("v9.8.7")
        with unittest.mock.patch.object(ts.subprocess, "run", side_effect=run):
            self.assertEqual(ts.running_version(d), "v9.8.7 build 3 (abc1234)")
        self.assertEqual(seen["creationflags"], 0x08000000 if os.name == "nt" else 0)
        self.assertEqual(seen["stdin"], subprocess.DEVNULL)


class AtServerStart(Temp):
    def test_the_page_server_works_it_out_before_it_serves(self):
        home = self.path("home")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home, "HOME": home, "USERPROFILE": home}), \
                unittest.mock.patch.object(tracker_web, "already_running", return_value=True), \
                unittest.mock.patch.object(tracker_web, "say"), \
                unittest.mock.patch.object(tracker_web.ts, "tracker_version") as asked:
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        asked.assert_called_once_with()


@unittest.skipUnless(main.NODE, "node not installed")
class OnThePages(unittest.TestCase):
    def test_the_foot_of_the_sidebar(self):
        r = main.run_page("""const see = () => [box("ver").textContent, box("ver").hidden];
          showSnap(snapOf({ version: "%s" })); const out = [see()]; showSnap(snapOf()); out.push(see()); return out;""" % NEW)
        self.assertEqual(r, [[NEW, False], ["", True]])   # an answer without one shows nothing

    def test_all_machines_shows_each_machines_own(self):
        r = merged.run2("""give([own("home desktop", [row("a1")], { version: "%s" }),
            block("m2", "office laptop", [row("b1")], { version: "v2.0.1+unreleased" }), block("m3", "old", [row("c1")])]);
          await load();
          const of = l => { const v = [...chipOf(l).walk()].find(e => e.classList.contains("mver"));
            return v ? v.textContent : null; };
          return [["home desktop", "office laptop", "old"].map(of), box("ver").textContent,
            lines().map(l => cell(l, "mach").title), chipOf("office laptop").classList.contains("stale")];""" % NEW)
        chips, foot, titles, stale = r
        self.assertEqual(chips, [NEW, "v2.0.1+unreleased", None])
        self.assertEqual(foot, NEW)
        self.assertCountEqual([t.split("\n")[1:] for t in titles], [[], ["v2.0.1+unreleased"], [NEW]])
        self.assertFalse(stale)


def older(sha, into):
    """The files of commit sha in into; skips the test when this copy has no such commit."""
    tar = into + ".tar"
    r = subprocess.run(["git", "-C", ROOT, "archive", "--format=tar", "-o", tar, sha], capture_output=True)
    if r.returncode != 0:
        raise unittest.SkipTest(f"commit {sha} is not in this copy")
    with tarfile.open(tar) as f:
        f.extractall(into)
    return into


@unittest.skipUnless(shutil.which("git"), "git not installed")
class OneVersionApart(Temp):
    def env(self, name):
        home = self.path(name)
        env = dict(os.environ, TRACKER_HOME=home, HOME=home, USERPROFILE=home)
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("TRACKER_BACKUP", None)
        return env

    def exchange(self, hub_code, sender_code, run):
        hub = subprocess.Popen([sys.executable, "-c", HUB_PROCESS, hub_code], env=self.env(run + "-hub"), text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(hub.communicate)
        self.addCleanup(hub.kill)
        port = json.loads(hub.stdout.readline())["port"]

        def ask(what, arg=None):
            hub.stdin.write(json.dumps([what, arg]) + "\n")
            hub.stdin.flush()
            return json.loads(hub.stdout.readline())
        token = ask("add", "sender")
        r = subprocess.run([sys.executable, "-c", SENDER_PROCESS, sender_code, f"http://127.0.0.1:{port}", token],
                           env=self.env(run + "-sender"), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        got = json.loads(r.stdout)
        self.assertEqual(got["lines"], [[True, tp.CHECK_OK]] * 2)
        self.assertEqual(got["sent"][-2:], [200, 204])   # the full push, then the heartbeat of the same snapshot
        self.assertEqual(ask("view"), [["sender", got["version"], 1]])
        return got["version"]

    def test_this_hub_takes_an_older_sender(self):
        for sha in OLDER:
            with self.subTest(sender=sha):
                code = older(sha, self.path(sha))
                self.assertEqual(self.exchange(ROOT, code, sha), ts.running_version(code))

    def test_an_older_hub_takes_this_sender(self):
        for sha in OLDER:
            with self.subTest(hub=sha):
                code = older(sha, self.path(sha))
                self.assertEqual(self.exchange(code, ROOT, sha), ts.running_version(ROOT))


if __name__ == "__main__":
    unittest.main()
