"""Update this clone to a newer release: look for one, say whether this copy may take it, take it, and go back when it
does not work. Used by the page server (tracker_web) and by `python tracker.py update`.

Every function that runs git takes the clone's folder as an argument. git is run with an argument list, never a shell.
Of GitHub's answer only a tag name that matches vN.N.N exactly is used. The update merges the commit that was checked,
never the tag's name, and only as a fast-forward; going back uses `git reset --keep`, which refuses rather than
overwrites a changed file. The steps that must survive the update are in tracker_update_helper.py.
"""
import contextlib
import datetime as dt
import glob
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

import tracker as t
import tracker_update_helper as h

if os.name == "nt":
    import msvcrt
else:
    import fcntl

HERE = os.path.dirname(os.path.abspath(__file__))
LINK_FILE = "link-version"     # at the clone's root: raised only when old and new cannot work together (README)
STATE_FILE = "update-state.json"
LOCK_FILE = "update.lock"      # in the data folder: one update at a time
HELPER = "tracker_update_helper.py"
API = "https://api.github.com/repos/{}/{}/releases/latest"
API_TIMEOUT = 15
API_MAX = 1_000_000            # bytes of the answer
LOOK_FIRST = 20                # seconds after the server's start
LOOK_EVERY = 6 * 3600
NEW_SERVER_WAIT = 60           # seconds the new page server has to answer
HELPER_WAIT = 20               # seconds the helper has to start
SELFTEST_TIMEOUT = 300
BRANCHES = ("main", "master")

_TAG = re.compile(r"v(\d{1,6})\.(\d{1,6})\.(\d{1,6})")
_GITHUB = re.compile(r"(?:https://(?:[^/@]+@)?github\.com/|git@github\.com:|ssh://(?:git@)?github\.com/)"
                     r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")
_UNFINISHED = ("checking", "merge", "install", "selftest", "restart", "back")

NO_RELEASE = "You have the newest release."
BUSY_UPDATE = "an update is already running"
BUSY_BACKUP = "a backup is running: try again when it is done"


class Refused(Exception):
    """One plain line for the person: why nothing was looked up or updated."""


def _plain(text):
    """git's last line without a user name or token of an address."""
    return re.sub(r"://[^/@\s]+@", "://", h.last_line(text))


def looks_by_itself():
    return os.environ.get("TRACKER_UPDATE_CHECK", "").strip().lower() not in ("off", "0", "no", "false")


def console_python(executable=None):
    """python.exe beside pythonw.exe: install writes the Python it runs with into the hook."""
    py = executable or sys.executable
    name = os.path.basename(py)
    if name.lower().startswith("pythonw"):
        py = os.path.join(os.path.dirname(py), "python" + name[len("pythonw"):])
    return py


# ---------------------------------------------------------------- versions, the release, may it update

def parse_tag(tag):
    m = _TAG.fullmatch(tag) if isinstance(tag, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


def base_of(version):
    """The release a version such as "v3.3.0 build 38 (abc1234)" is based on."""
    return parse_tag((version or "").split()[0].split("+")[0]) if (version or "").strip() else None


def origin(clone):
    """(owner, repo) of the clone's own origin on github.com, or None."""
    r = h.git(clone, "config", "--get", "remote.origin.url")
    m = _GITHUB.fullmatch(r.stdout.strip()) if r.returncode == 0 else None
    if not m or m.group(1) in (".", "..") or m.group(2) in (".", ".."):
        return None
    return m.group(1), m.group(2)


def release_url(src, tag):
    return f"https://github.com/{src[0]}/{src[1]}/releases/tag/{tag}"


def latest(owner, repo):
    """GitHub's newest release of the repo, or None when it has none. No token and nothing about this computer or
    its user is sent."""
    req = urllib.request.Request(API.format(owner, repo),
                                 headers={"User-Agent": "claude-tracker", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
            raw = r.read(API_MAX + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise Refused(f"GitHub did not answer the question for the newest release (error {e.code}).")
    except (OSError, ValueError) as e:
        raise Refused(f"GitHub could not be reached ({type(e).__name__}).")
    try:
        data = json.loads(raw) if len(raw) <= API_MAX else None
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise Refused("GitHub's answer about the newest release could not be read.")
    return data


def _commit(clone, name):
    r = h.git(clone, "rev-parse", "-q", "--verify", name + "^{commit}")
    return r.stdout.strip() if r.returncode == 0 else ""


def fetch_release(clone, tag):
    """The commit of release tag on origin, fetched; no file of the clone is touched."""
    ref = "refs/tags/" + tag
    r = h.git(clone, "ls-remote", "origin", ref, ref + "^{}")
    if r.returncode:
        raise Refused(f"origin could not be asked for {tag}: {_plain(r.stderr)}")
    found = {name: sha for sha, _, name in (x.partition("\t") for x in r.stdout.splitlines())}
    remote = found.get(ref + "^{}") or found.get(ref)   # an annotated tag's own id is not the commit's
    if not remote:
        raise Refused(f"origin has no tag {tag}.")
    local = _commit(clone, ref)
    if not local:
        r = h.git(clone, "fetch", "--no-tags", "origin", f"{ref}:{ref}")
        if r.returncode:
            raise Refused(f"{tag} could not be fetched: {_plain(r.stderr)}")
        local = _commit(clone, ref)
    if local != remote:
        raise Refused(f"The tag {tag} on this computer is on another commit than on origin, so nothing is updated. "
                      f"If the one here is wrong, delete it: git tag -d {tag}")
    return local


def _link(text):
    text = text.strip()
    return int(text) if re.fullmatch(r"\d{1,6}", text) and int(text) > 0 else None


def link_here(clone):
    """The link version of the files in the clone: 1 without the file (every release before it), None unreadable."""
    try:
        with open(os.path.join(clone, LINK_FILE), encoding="ascii") as f:
            return _link(f.read(100))
    except FileNotFoundError:
        return 1
    except (OSError, ValueError):
        return None


def link_at(clone, commit):
    r = h.git(clone, "ls-tree", "--name-only", commit, "--", LINK_FILE)
    if r.returncode:
        return None
    if not r.stdout.strip():
        return 1
    r = h.git(clone, "show", f"{commit}:{LINK_FILE}")
    return _link(r.stdout[:100]) if r.returncode == 0 else None


def may_update(clone, commit, tag):
    """"" when this copy may move to commit by itself, else one line that says what to do."""
    own = h.git(clone, "rev-parse", "--show-toplevel")
    if not os.path.isdir(os.path.join(clone, ".git")) or own.returncode \
            or os.path.normcase(os.path.realpath(own.stdout.strip())) != os.path.normcase(os.path.realpath(clone)):
        return f"This copy is not a git clone of its own, so it cannot update itself: get {tag} as you got this copy."
    branch = h.git(clone, "symbolic-ref", "-q", "--short", "HEAD")
    if branch.returncode or branch.stdout.strip() not in BRANCHES:
        where = f"branch {branch.stdout.strip()}" if branch.returncode == 0 else "a pinned version"
        return f"This copy is on {where}, so it is left alone. To update: run git switch main, then Check now."
    changed = h.git(clone, "status", "--porcelain", "--untracked-files=no")
    if changed.returncode:
        return f"git cannot tell whether files were changed here: {_plain(changed.stderr)}"
    if changed.stdout.strip():
        return ("Files of the tracker were changed here, and they are never overwritten. git status lists them; put "
                "them away, then Check now.")
    if h.git(clone, "merge-base", "--is-ancestor", "HEAD", commit).returncode:
        return f"This copy has commits that {tag} does not have, so update it with git yourself."
    return ""


_CUT_OFF = ("checking", "merge", "install", "selftest", "back")


def _ours(s):
    """Whether the update of state s put the new files there, or may have: it merged, or it stopped in the merge."""
    return bool(s.get("merged")) or "merge" in (s.get("step"), s.get("cut"))


def finish_offer(clone, s, link):
    """The offer to finish the update of state s, or None: the update put the new files there, HEAD is still on them,
    and it did not end well. Not after a way back that left the old files (whatever is there now was put there by
    someone else). A changed file is no reason to hide the offer: "cannot" names it. "restart" is not offered: that is
    the hand-over to the new page server, whose start turns it into done or failed."""
    step, tag, to = s.get("step"), s.get("tag"), s.get("to")
    if not (step in _CUT_OFF or step == "failed" and s.get("left") != "old") or not _ours(s) or not parse_tag(tag) \
            or not to or not s.get("from") or h.head(clone) != to \
            or h.files_are(clone, s["from"], to) not in ("new", "mixed"):
        return None
    theirs = link_at(clone, to)
    return {"tag": tag, "commit": to, "url": str(s.get("url") or ""), "finish": True,
            "breaks": link is not None and theirs is not None and theirs != link,
            "cannot": may_update(clone, to, tag)}


def unfinished(clone, link):
    """finish_offer of the state as it is, when no update is going on. Needs no network."""
    s = read_state()
    if not s or locked() or (s.get("step") == "back" and h.alive(s.get("helper"))):
        return None
    return finish_offer(clone, s, link)


def look(clone, version, link, get=None):
    """The release to offer, or None when this copy has the newest: {"tag", "commit", "url", "breaks", "cannot"},
    and "finish" for one whose update did not finish (unfinished). A release newer than that one comes first.
    version is that of the running code, link its link version. Raises Refused."""
    if not os.path.exists(os.path.join(clone, ".git")):   # in another repo git would answer, and fetch, for that one
        raise Refused("This copy is not a git clone, so it cannot look for releases: get new ones as you got this one.")
    half = unfinished(clone, link)
    try:
        newer = _newer(clone, link, get, parse_tag(half["tag"]) if half else base_of(version) or (0, 0, 0))
    except Refused:
        if not half:
            raise
        return half   # finishing needs no network
    return newer or half


def _newer(clone, link, get, above):
    src = origin(clone)
    if not src:
        raise Refused("This copy has no address on github.com as its origin, so it cannot look for releases.")
    data = (get or latest)(*src)
    if data is None or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name")
    number = parse_tag(tag)
    if not number or number <= above:
        return None
    commit = fetch_release(clone, tag)
    if h.git(clone, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
        return None
    theirs = link_at(clone, commit)
    if link is None or theirs is None:
        cannot = f"The file {LINK_FILE} cannot be read, so {tag} is not taken by itself: update with git yourself."
    else:
        cannot = may_update(clone, commit, tag)
    return {"tag": tag, "commit": commit, "url": release_url(src, tag),
            "breaks": link is not None and theirs is not None and theirs != link, "cannot": cannot}


# ---------------------------------------------------------------- the state, the lock

def state_path():
    return t.shared_path(STATE_FILE)   # one for every profile, as the clone it speaks of is


def read_state():
    return h.read_state(state_path())


def write_state(data):
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    h.write_state(state_path(), data)


def _unlock(fd):
    """Windows frees a closed file's lock only some time later: the next one would find it still taken."""
    with contextlib.suppress(OSError):
        if os.name == "nt":
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def update_lock():
    """One update at a time in this data folder; the system frees it when its process ends. Raises Refused."""
    lock = t.shared_path(LOCK_FILE)
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused(BUSY_UPDATE)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def backup_still():
    """No backup while the files change: the lock the scheduled task and Back up now take. Raises Refused."""
    d = t.backup_dir()
    if not os.path.isdir(os.path.join(d, ".git")):
        yield
        return
    import tracker_backup
    try:
        held = tracker_backup.lock(d)
        held.__enter__()
    except RuntimeError:
        raise Refused(BUSY_BACKUP)
    try:
        yield
    finally:
        held.__exit__(None, None, None)


def locked():
    try:
        with update_lock():
            return False
    except Refused:
        return True
    except OSError:
        return False


def preimport(folder=HERE):
    """Load every tracker module beside this one now, so that the run that goes on while the files change never loads a
    new file into itself."""
    for path in glob.glob(os.path.join(folder, "tracker*.py")):
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            importlib.import_module(name)
        except Exception as e:
            t.log(f"update: cannot load {name} before the update: {type(e).__name__}")


def at_start(clone):
    """What the update that was under way came to, decided by a page server that starts now. It only notes it."""
    s = read_state()
    step = s.get("step")
    if step in _UNFINISHED:
        if step == "restart" and h.head(clone) == s.get("to"):
            write_state(dict(s, step="done", told=False))
            t.log(f"update: updated to {s.get('tag')}")
            return
        if step == "restart":
            data = h.ended(clone, s, "the files are not those of the new version after the restart")
        elif locked() or (step == "back" and h.alive(s.get("helper"))):
            return   # still going on
        else:
            data = h.ended(clone, s, f"it stopped during the step \"{step}\"")
            data["reason"] += (" Press Finish update (or run python tracker.py update --now)."
                               if finish_offer(clone, data, None) else
                               " Run python tracker.py selftest in the tracker's folder.")
        write_state(data)
        t.log(f"update: {data['reason']}")
    _done_by_hand(clone)


def installed(clone, code):
    """`tracker.py install` ran to its end (exit code): noted for an update that did not finish, whose new files are
    here, so that the next page server does not ask to finish what was finished by hand."""
    s = read_state()
    if s.get("step") not in (*_CUT_OFF, "failed") or h.head(clone) != s.get("to") or locked() \
            or (s.get("step") == "back" and h.alive(s.get("helper"))):
        return   # no such update, or this install is an update's own
    before = s.get("install_before")
    if code == 0 or (before and code == before[0]):
        write_state(dict(s, installed_by_hand=True))


def _done_by_hand(clone):
    """install was run by hand on the new files (README "Update") and selftest says nothing new: it is done."""
    s = read_state()
    if s.get("step") != "failed" or not s.get("installed_by_hand") or not finish_offer(clone, s, None):
        return
    fails, broken = selftest(clone, console_python())
    if fails - set(s.get("fails_before") or ()) or (broken and not s.get("broken_before")):
        return
    write_state(dict(s, step="done", told=True))
    t.log(f"update: {s.get('tag')} was finished by hand")


# ---------------------------------------------------------------- the steps

def selftest(clone, python):
    """(FAIL lines with their numbers left out, whether selftest itself did not run to its end)."""
    code, out, err = h.tracker(clone, python, ["selftest"], timeout=SELFTEST_TIMEOUT)
    fails = {re.sub(r"\d+", "#", x.strip()) for x in out.splitlines() if x.startswith("FAIL")}
    return fails, code < 0 or "Traceback" in err or (code != 0 and not fails)


def start_helper(spec):
    """Copy the helper out of the clone and start it; returns its folder once it says it is ready. Raises Refused."""
    folder = tempfile.mkdtemp(prefix="tracker-update-")
    shutil.copyfile(os.path.join(HERE, HELPER), os.path.join(folder, HELPER))
    with open(os.path.join(folder, "spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f)
    proc = subprocess.Popen([spec["server_python"], "-I", os.path.join(folder, HELPER),
                             os.path.join(folder, "spec.json")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, cwd=folder, close_fds=True, **h.no_window())
    end = time.monotonic() + HELPER_WAIT
    while time.monotonic() < end and proc.poll() is None:
        if os.path.isfile(os.path.join(folder, h.READY_FILE)):
            return folder
        time.sleep(0.05)
    proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(h.KILL_WAIT)
    shutil.rmtree(folder, ignore_errors=True)
    raise Refused("the helper that would put the old version back did not start")


class Updater:
    """One server run's (or one command's) knowledge of releases, and the update itself. version and the link version
    are those of the code as it was started. get: asks for the newest release (latest)."""

    def __init__(self, clone, version, get=None, install=None):
        self.clone, self.version, self.get = clone, version, get
        self.install = os.name == "nt" if install is None else install
        self.link = link_here(clone)
        self.started = h.head(clone)   # the commit this run's code is from
        self.offer, self.checked, self.note = None, "", ""
        self.checking, self.updating = False, ""
        self.working = threading.Lock()   # one look or update at a time: both fetch
        self.helper_dir = ""

    def check(self, manual=False):
        """Look for a release. A look by itself that fails says nothing and keeps the last offer."""
        if self.updating or not self.working.acquire(blocking=manual):
            return
        try:
            self.checking = True
            try:
                self.offer = look(self.clone, self.version, self.link, self.get)
                note = "" if self.offer else NO_RELEASE
                self.checked = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            except Refused as e:
                note = str(e)
            except Exception as e:
                t.log(f"update: look failed: {type(e).__name__}")
                note = "Looking for a release failed: see tracker.log."
            if manual:
                self.note = note
        finally:
            self.checking = False
            self.working.release()

    def loop(self, stop):
        wait = LOOK_FIRST
        while not stop.wait(wait):
            wait = LOOK_EVERY
            self.check()

    def view(self):
        """What the page shows. Runs no git and touches no network."""
        s = read_state()
        step, told = s.get("step"), s.get("told") is True
        failed = done = None
        if step == "failed" and not told:
            failed = {"tag": str(s.get("tag") or ""), "reason": str(s.get("reason") or ""),
                      "url": str(s.get("url") or "")}
        if step == "done" and not told:
            done = str(s.get("tag") or "")
        o = self.offer
        offer = None if not o else {"tag": o["tag"], "url": o["url"], "breaks": o["breaks"], "cannot": o["cannot"],
                                    "later": s.get("later") == o["tag"], "finish": bool(o.get("finish"))}
        return {"running": self.version, "checked": self.checked, "checking": self.checking, "note": self.note,
                "updating": self.updating, "offer": offer, "failed": failed, "done": done or "",
                "note_done": str(s.get("note") or "") if done else ""}

    def later(self):
        """Put away what the bar shows: the word about the last update, else the offered release until the next one.
        False when a running update holds the state, so nothing was written."""
        if self.updating or locked():
            return False
        s = read_state()
        if s.get("step") in ("done", "failed") and s.get("told") is not True:
            s["told"] = True
            if s["step"] == "failed" and self.offer and not self.offer.get("finish") \
                    and self.offer["tag"] == s.get("tag"):   # another, newer release stays offered
                s["later"] = self.offer["tag"]
        elif self.offer:
            s["later"] = self.offer["tag"]
        else:
            return True
        write_state(s)
        return True

    def run(self, offer, server=None):
        """Take the release in offer. server: {"run", "pid", "port", "python"} of the page server that will restart
        afterwards, else None. Returns (ok, message). With server and ok, the state is "restart": the caller restarts
        now, and the helper watches."""
        def mine():   # the state, when it is of this update: it says where the update started and what it did
            s = read_state()
            return s if s.get("to") == offer["commit"] else {"tag": offer["tag"], "url": offer["url"]}
        try:
            with self.working, update_lock(), backup_still():
                return self._run(offer, server)
        except KeyboardInterrupt:
            if mine().get("step") in _UNFINISHED:
                self._failed(mine(), "stopped (KeyboardInterrupt)")
            raise
        except Refused as e:
            if str(e) == BUSY_UPDATE:   # the state is the other update's
                return False, BUSY_UPDATE
            return self._failed(mine(), str(e))
        except Exception as e:
            t.log(f"update: {type(e).__name__}: {e}")
            return self._failed(mine(), f"it failed ({type(e).__name__}): see tracker.log")

    def _failed(self, s, why, detail="", setup=None):
        data = h.ended(self.clone, s, why, detail, setup)
        try:
            write_state(dict(data, later=read_state().get("later")))
        except OSError as e:
            t.log(f"update: cannot write {STATE_FILE}: {type(e).__name__}")
        t.log(f"update to {data.get('tag')} failed: {data['reason']}")
        half = finish_offer(self.clone, data, self.link)
        if half:   # the page offers at once what the next look would
            self.offer = half
        elif self.offer and (self.offer.get("finish") or h.head(self.clone) == self.offer["commit"]):
            self.offer = None   # a normal update to where the copy already is would measure the new code against itself
        return False, data["reason"]

    def _run(self, offer, server):
        clone, tag, new = self.clone, offer["tag"], offer["commit"]
        old = h.head(clone)
        python = console_python()
        wsl = self.wsl_pair()
        finish, last = bool(offer.get("finish")), read_state()
        if finish and last.get("merged"):   # go back to where that update started; only when it put the files there
            start = _commit(clone, str(last.get("from") or ""))
            if start and not h.git(clone, "merge-base", "--is-ancestor", start, "HEAD").returncode:
                old = start
        s = {"step": "checking", "tag": tag, "url": offer["url"], "from": old, "to": new,
             "old_version": self.version, "later": last.get("later"), "wsl": wsl}
        if finish:   # what that update did, and measured before the new files came
            s.update({k: last[k] for k in ("merged", "installed_new", "install_before", "fails_before",
                                           "broken_before") if k in last})
            s["cut"] = last.get("cut") or last.get("step")

        def step(name, **more):
            s.update(more, step=name)
            write_state(s)

        step("checking")
        why = may_update(clone, new, tag) or ("" if old else "git cannot read the version of this copy")
        if not why and not finish and old == new:
            why = f"this copy is already on the files of {tag}: run python tracker.py install"
        if not why and finish and h.head(clone) != new:
            why = "the files are no longer those of the update that did not finish: press Check now"
        if not why and not finish and fetch_release(clone, tag) != new:
            why = f"the tag {tag} was moved since it was offered: press Check now"
        if why:
            return self._failed(s, why)
        preimport()
        if isinstance(s.get("fails_before"), list):
            before, was_broken = set(s["fails_before"]), bool(s.get("broken_before"))
        else:
            before, was_broken = selftest(clone, python)
        install_before = s.get("install_before")   # what install already says with the code from before the update
        if not finish and self.install:
            code, out, err = h.tracker(clone, python, ["install"])
            if code > 0 and "Traceback" not in err:
                install_before = [code, h.norm(h.problem_line(out, err) or "exit code %s" % code)]
        s.update(install_before=install_before, fails_before=sorted(before), broken_before=was_broken)
        if server:
            self.helper_dir = start_helper({
                "clone": clone, "state": state_path(), "from": old, "to": new, "python": python,
                "server_python": server["python"], "install": self.install, "install_before": install_before,
                "wsl": wsl, "port": server["port"],
                "old_run": server["run"], "old_pid": server["pid"], "wait": NEW_SERVER_WAIT,
                "log": t.path("tracker.log"), "restart_log": t.path("restart.log")})
        note = ""

        def back(reason):
            return self._failed(s, reason, *h.go_back(clone, old, new, python, self.install, wsl, install_before))
        try:
            step("merge")
            r = h.git(clone, "merge", "--ff-only", "--no-stat", new)
            if not finish and h.head(clone) == new:
                s["merged"] = True
            if r.returncode or h.head(clone) != new:
                why = f"git did not take the new files: {_git_why(r.stderr)}"
            if not why:
                step("install", installed_new=True)
                why, note = h.set_up(clone, python, self.install, wsl, install_before)
            if not why:
                step("selftest")
                after, broken = selftest(clone, python)
                new_fails = sorted(x for x in after - before if not ("WSL was not updated" in note and "WSL " in x))
                if broken and not was_broken:
                    why = "selftest of the new version does not run to its end"
                elif new_fails:
                    why = f"selftest of the new version: {new_fails[0][:200]}"
            if not why:
                step("restart" if server else "done", note=note, told=False)
        except Exception as e:
            t.log(f"update: {type(e).__name__}: {e}")
            why = f"it failed ({type(e).__name__}): see tracker.log"
        except BaseException as e:   # Ctrl+C in `update --now`
            back(f"stopped ({type(e).__name__})")
            raise
        if why:
            return back(why)
        t.log(f"update: the files are those of {tag}" + (f"; {note}" if note else ""))
        return True, note

    @staticmethod
    def wsl_pair():
        """[distro, user] when this Windows computer also tracks WSL (wsl-setup), else None."""
        cfg = t.wsl_config() if os.name == "nt" else None
        return [cfg["distro"], cfg["user"]] if cfg else None

    def restarting(self, popen=subprocess.Popen):
        """The popen for restart_self after an update: it tells the helper the new server's process."""
        def start(*args, **kwargs):
            proc = popen(*args, **kwargs)
            try:
                with open(os.path.join(self.helper_dir, h.PID_FILE), "w", encoding="ascii") as f:
                    f.write(str(proc.pid))
            except (OSError, ValueError, TypeError):
                pass
            return proc
        return start


def _git_why(stderr):
    """git's own reason: the "error:" or "fatal:" line, which its advice follows."""
    lines = [x.strip() for x in (stderr or "").splitlines() if x.strip()]
    for n, x in enumerate(lines):
        if x.startswith(("error:", "fatal:")):
            files = [y for y in lines[n + 1:] if not y.startswith(("Please", "Aborting", "error:", "fatal:", "hint:"))]
            return _plain(x) if not x.endswith(":") or not files else f"{_plain(x)} {files[0][:120]}"
    return _plain(stderr)


# ---------------------------------------------------------------- python tracker.py update

def command(args, clone=HERE, get=None, running=None, install=None):
    """`update` looks and says; `update --now` takes the release (`--all`: also one that the other computers must take
    too). running: says whether a page server is up."""
    if args not in ([], ["--now"], ["--now", "--all"]):
        print("usage: python tracker.py update [--now [--all]]")
        return 2
    import tracker_snapshot
    colour, mode = t._start_colour()

    def say(word, text):
        shown = f"\x1b[{t.STATUS_COLOURS[word]}m{word}\x1b[0m" if colour else word
        print(shown + " " * (6 - len(word)) + text, flush=True)

    try:
        up = Updater(clone, tracker_snapshot.running_version(clone), get=get, install=install)
        now = bool(args)
        if now and running and running():
            say("FAIL", "the page server is running: press Update now on the sessions page (or Settings > Server > "
                        "Stop server first)")
            return 1
        up.check(manual=True)
        say("INFO", f"this computer runs {up.version}")
        offer = up.offer
        if not offer:
            ok = up.note == NO_RELEASE
            say("OK" if ok else "FAIL", up.note)
            return 0 if ok else 1
        say("INFO", (f"The update to {offer['tag']} did not finish" if offer.get("finish")
                     else f"New software is available: {offer['tag']}") + f"  {offer['url']}")
        if offer["breaks"]:
            say("WARN", BREAKS)
        if offer["cannot"]:
            say("FAIL" if now else "WARN", offer["cannot"])
            return 1 if now else 0
        if not now:
            say("OK", f"to {'finish' if offer.get('finish') else 'update'}: python tracker.py update --now"
                      + (" --all" if offer["breaks"] else ""))
            return 0
        if offer["breaks"] and "--all" not in args:
            say("FAIL", "nothing was changed: to update this computer now, add --all")
            return 1
        say("INFO", f"updating to {offer['tag']}...")
        try:
            ok, message = up.run(offer)
        except KeyboardInterrupt:
            say("FAIL", read_state().get("reason") or "stopped: run python tracker.py update to see where this copy is")
            return 1
        if not ok:
            say("FAIL", message)
            return 1
        if message:
            say("WARN", message)
        say("OK", f"Updated to {offer['tag']}. Restart open Claude Code sessions: they still use the old commands and "
                  "tools.")
        return 0
    finally:
        if mode is not None:
            with contextlib.suppress(Exception):
                sys.stdout.flush()
                t._console_mode(mode)


BREAKS = ("Update all your computers together: this release changes how they talk to each other, so sends to a hub and "
          "session moves between an updated computer and one that is not do not work.")
