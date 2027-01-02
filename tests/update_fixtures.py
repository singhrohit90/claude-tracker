"""A made-up published repo for the update tests: a bare "origin" in a temp folder, a clone of it whose origin address
reads as one on github.com (git's insteadOf leads it to the bare repo), and releases as annotated tags. The repo's
tracker.py is a stand-in whose install, selftest and serve do what a test says; it notes each run in steps.log of the
data folder."""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_update as u  # noqa: E402

ADDRESS = "https://github.com/some-owner/some-repo.git"

STUB = '''import json, os, sys, time
VERSION, INSTALL, SELFTEST, WSL, SERVE = {version!r}, {install!r}, {selftest!r}, {wsl!r}, {serve!r}


def note(text):
    with open(os.path.join(os.environ["TRACKER_HOME"], "steps.log"), "a") as f:
        f.write(text + "\\n")


cmd = sys.argv[1]
note(cmd + " " + VERSION)
if cmd == "install":
    if isinstance(INSTALL, list):   # [exit code, what it prints...]
        print(*INSTALL[1:], sep="\\n")
        sys.exit(INSTALL[0])
    sys.exit(INSTALL)
if cmd == "wsl-setup":
    sys.exit(WSL)
if cmd == "selftest":
    if SELFTEST is None:
        raise RuntimeError("broken")
    for line in SELFTEST:
        print(line)
    sys.exit(1 if any(x.startswith("FAIL") for x in SELFTEST) else 0)
if cmd == "serve":
    exec(SERVE)
'''


def git(d, *args):
    r = subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def remove(folder):
    """rmtree that also removes git's read-only object files (Windows)."""
    def writable(call, path, _):
        with contextlib.suppress(OSError):
            os.chmod(path, 0o700)
            call(path)
    shutil.rmtree(folder, onerror=writable)


class Repo(unittest.TestCase):
    """self.clone runs v1.0.0. release() publishes on origin what the clone does not have yet."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="tracker-update-test-")
        self.addCleanup(remove, tmp)
        self.root = os.path.realpath(tmp)
        self.origin, self.maker, self.clone, self.home = (os.path.join(self.root, n)
                                                          for n in ("origin.git", "maker", "clone", "home"))
        os.makedirs(self.home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home,
                                                    "TRACKER_BACKUP": os.path.join(self.root, "backup")})
        env.start()
        self.addCleanup(env.stop)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True, capture_output=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.maker], check=True, capture_output=True)
        git(self.maker, "config", "core.autocrlf", "false")
        git(self.maker, "remote", "add", "origin", self.origin)
        self.commit("v1.0.0", files={"notes.txt": "one\n", ".gitignore": "__pycache__/\n"})
        git(self.maker, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
        git(self.maker, "push", "-q", "origin", "main", "v1.0.0")
        subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", self.origin, self.clone], check=True,
                       capture_output=True)
        git(self.clone, "config", "remote.origin.url", ADDRESS)
        git(self.clone, "config", f"url.{self.origin.replace(os.sep, '/')}.insteadOf", ADDRESS)
        self.old = git(self.clone, "rev-parse", "HEAD")
        self.answer = None   # what the stand-in for GitHub says

    def commit(self, version, files=None, install=0, selftest=(), wsl=0, serve="pass", stub=True):
        if stub:
            put(os.path.join(self.maker, "tracker.py"),
                STUB.format(version=version, install=install,
                            selftest=None if selftest is None else list(selftest), wsl=wsl, serve=serve))
        for name, text in (files or {}).items():
            put(os.path.join(self.maker, name), text)
        git(self.maker, "add", "-A")
        git(self.maker, "commit", "-q", "--allow-empty", "-m", version)

    def release(self, tag="v1.1.0", annotated=True, publish=True, **what):
        """Commit, tag and push a release; returns its commit."""
        self.commit(tag, **what)
        git(self.maker, "tag", *(["-a", "-m", tag] if annotated else []), tag)
        git(self.maker, "push", "-q", "origin", "main", "refs/tags/" + tag)
        if publish:
            self.answer = {"tag_name": tag, "draft": False, "prerelease": False,
                           "html_url": "https://example.invalid/not-used", "body": "<b>not used</b>"}
        return git(self.maker, "rev-parse", "HEAD")

    def updater(self, version="v1.0.0", **kw):
        kw.setdefault("install", True)
        return u.Updater(self.clone, version, get=lambda owner, repo: self.answer, **kw)

    def offered(self, **kw):
        up = self.updater(**kw)
        up.check(manual=True)
        return up

    def head(self):
        return git(self.clone, "rev-parse", "HEAD")

    def status(self):
        return git(self.clone, "status", "--porcelain", "--untracked-files=no")

    def steps(self):
        try:
            return read(os.path.join(self.home, "steps.log")).splitlines()
        except FileNotFoundError:
            return []
