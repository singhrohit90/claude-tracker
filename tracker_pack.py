"""Session move: put one session into a pack and take it out again on another computer.

    python tracker.py move-setup [--folder <synced folder>] [--projects <folder>] [--personal <profile label>]...
    python tracker.py move-out <session id> [--folder <project folder>] | --cancel <session id>
    python tracker.py session-pull [<session id>] [--profile <label>] [--folder <project folder>] [--force]
                                   | --list | --release <session id>
    python tracker.py session-check [<session id>]      what happened, and what to do now (tracker_check.py)

The rule everything here keeps: whatever fails, the session can be resumed in at most one place. move-out therefore
puts the transcript away BEFORE it offers the pack (a crash in between leaves no copy to resume, and --cancel brings
it back), and session-pull puts the transcript in place last and undoes everything when a step fails (only a
fast-forward of the repo's branch stays).

A pack is untrusted when it is read: only the names in _safe_name are unpacked, folders are worked out here and never
taken from the pack, nothing in it is run, and a git address in it is compared but never cloned.
Where packs and records are kept: tracker_move.py. Git runs through tracker_backup.git (no prompt, no window).
"""
import contextlib
import datetime as dt
import errno
import functools
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import types
import uuid
import zipfile

import tracker as t
import tracker_backup
import tracker_move

if os.name == "nt":
    import msvcrt
else:
    import fcntl

FORMAT = 1
SETTING = "session_move"                 # in tracker-machine.json; never in the backup (safe_machine_settings)
KEEP = "session-move-backup"             # in the profile's Claude folder: what was put away or replaced
MAX_FILES = 20_000
MAX_BYTES = 4 * 1024 ** 3                # unpacked, all files together
MAX_MANIFEST = 8 * 1024 ** 2
MAX_KEY = 200                            # Claude Code cuts and hashes a longer project folder name
QUIET_SECONDS = 120                      # a transcript written more recently than this may still be open
GIT_SECONDS = 180
LEFT_MAX = 30
NOTES = ("learn.md", "claude.md", "claude.local.md")
JUNK = {"target", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".idea", ".vscode"}
_DEVICES = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}
_BAD_CHARS = re.compile('[\x00-\x1f\x7f-\x9f<>:"|?*\\\\/]')
_BRANCH = re.compile(r"[^\W_][\w./+@#=,-]{0,199}")
_HEAD = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
ALIVE = t.claude_alive                   # tests replace it
WINDOWS = os.name == "nt"


class Refused(Exception):
    """A reason not to move the session. Nothing was changed, or it was all undone. problems: the reasons one by one
    for the sessions page, without the words that only fit a command typed in a terminal. choices: the profile labels
    one of which must be chosen."""

    def __init__(self, text, problems=None, choices=()):
        super().__init__(text)
        self.problems = problems or [text]
        self.choices = list(choices)


class Busy(Refused):
    """Another move command holds this computer's lock: the same call may work later."""


class Used(Refused):
    """The only reason is that the session may still be running: the same call may work later."""


class NotHere(Refused):
    """The pack is not here, or not all of it yet."""


class Damaged(Refused):
    """The pack has the right size and the wrong content: it may still be syncing."""


UNREAD_WSL = ("The pins and hides made in WSL could not be read. If you hid this session there, hide it again on "
              "the other computer.")


# ---------------------------------------------------------------- settings

def settings(moving=False):
    """This computer's id, label and session_move settings. Refused when they are missing or unusable. moving: also
    when a personal profile is gone; what only takes back or lists must go on working then."""
    info, why = t.read_machine()
    s = info.get(SETTING) if info else None
    if why:
        raise Refused(why)
    if not isinstance(s, dict) or not isinstance(s.get("folder"), str) or not s["folder"]:
        raise Refused('session move is not set up here. Run: python tracker.py move-setup --folder "<synced folder>"',
                      ["session move is not set up here (Settings > Session move)"])
    if not t.valid_machine_id(info["id"]):
        raise Refused(t.BACKUP_BAD_ID)
    if not os.path.isdir(s["folder"]):
        raise Refused(f"the synced folder {s['folder']} is not there")
    personal = s.get("personal") if isinstance(s.get("personal"), list) else []
    labels = {p["label"].casefold() for p in t.profiles()[0]}
    gone = [p for p in personal if isinstance(p, str) and p.casefold() not in labels]
    if gone and moving:   # else its sessions would count as work, and land in a work profile
        still = "".join(f' --personal "{p}"' for p in personal if isinstance(p, str) and p not in gone)
        raise Refused(f'no profile here is labelled "{gone[0]}" any more. Name every personal profile (the list is '
                      f"replaced): python tracker.py move-setup{still} --personal <new label>"
                      + ("" if still else ", or --personal none"),
                      [f'no profile here is labelled "{gone[0]}" any more: choose the personal profiles again in '
                       "Settings > Session move"])
    return {"id": info["id"], "label": t.machine_label(), "folder": s["folder"],
            "projects": s.get("projects") if isinstance(s.get("projects"), str) else "",
            "personal": {p.casefold() for p in personal if isinstance(p, str)}}


def stored():
    """The session_move settings as they are in the file, for the Settings screen. Unlike settings() it never refuses:
    a value of the wrong type (the file is edited by hand too) counts as not set."""
    info, why = t.read_machine()
    s = info.get(SETTING) if info else None
    s = s if isinstance(s, dict) else {}
    folder, projects = (s[k] if isinstance(s.get(k), str) else "" for k in ("folder", "projects"))
    personal = [p for p in s["personal"] if isinstance(p, str)] if isinstance(s.get("personal"), list) else []
    labels = [p["label"] for p in t.profiles()[0] if p["label"]]
    mine, here = {p.casefold() for p in personal}, {x.casefold() for x in labels}
    return {"windows": WINDOWS, "problem": why, "folder": folder, "projects": projects,
            "missing": bool(folder) and not os.path.isdir(folder),
            "profiles": [{"label": x, "personal": x.casefold() in mine} for x in labels],
            "gone": [p for p in personal if p.casefold() not in here]}


def setup(folder=None, projects=None, personal=None):
    """Save what is given (None: leave it) and return the stored settings."""
    problem = next((f"{p} is not an existing folder with a full path" for p in (folder, projects)
                    if p and not (os.path.isabs(p) and os.path.isdir(p))), "")
    labels = {s["label"].casefold() for s in t.profiles()[0]}
    if personal and [p.casefold() for p in personal] == ["none"] and "none" not in labels:
        personal = []
    problem = problem or next((f'no profile is labelled "{p}" here' for p in personal or []
                               if p.casefold() not in labels), "")
    if problem:
        raise Refused(problem)
    if t.ensure_machine() is None:
        raise Refused(f"cannot read or create {t.machine_path()}")
    with t._machine_lock:
        info, why = t.read_machine()
        if info is None:
            raise Refused(why)
        old = info.get(SETTING) if isinstance(info.get(SETTING), dict) else {}
        new = dict(old, **{k: v for k, v in (("folder", folder and os.path.normpath(folder)),
                                             ("projects", projects and os.path.normpath(projects)),
                                             ("personal", personal)) if v is not None})
        if new != old:
            err = t._write_machine(dict(info, **{SETTING: new}))
            if err:
                raise Refused(f"cannot write {t.machine_path()}: {err}")
    return new


def stores(s):
    return tracker_move.FolderStateStore(s["folder"]), tracker_move.FolderPackStore(s["folder"])


# ---------------------------------------------------------------- small helpers

def _clean(text, limit):
    """Text from a file or a pack as one printable line, for a record or the screen."""
    return "".join(c if c.isprintable() else " " for c in str(text))[:limit].strip()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _now():
    return int(time.time())


def _pack_time():
    """The time for a new pack, always later than the last one's: packs are put in order by it, and a clock can be set
    back."""
    f = os.path.join(t.default_home(), KEEP, "last-pack")
    try:
        with open(f, encoding="ascii") as fh:
            last = int(fh.read(30))
    except (OSError, ValueError):
        last = 0
    now = max(_now(), last + 1)
    with open(f, "w", encoding="ascii") as fh:
        fh.write(str(now))
    return now


def _stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _alone(fn):
    """One move command at a time on this computer: what a killed one left and what a running one is doing look the
    same on disk. The lock is the system's, so it goes with the process."""
    @functools.wraps(fn)
    def run(*args, **kw):
        folder = os.path.join(t.default_home(), KEEP)
        os.makedirs(folder, exist_ok=True)
        fd = os.open(os.path.join(folder, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                if os.name == "nt":
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Busy("another move command is still running on this computer: wait until it is done (a large "
                           "session can take minutes)") from None
            try:
                return fn(*args, **kw)
            finally:
                if os.name == "nt":   # Windows frees a closed file's lock only some time later
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)
    return run


def _patiently(fn, *args):
    """fn(*args), tried again for a moment while Windows refuses it (a scanner has the file open)."""
    for left in range(9, -1, -1):
        try:
            return fn(*args)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.1)


def _move(src, dst):
    """Rename a file or folder, also to another drive. Never replaces anything."""
    if os.path.lexists(dst):
        raise FileExistsError(f"{dst} already exists")
    try:
        _patiently(os.rename, src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    # another drive: a full copy first; then the original goes in one step, so it is never half gone
    # short names: the path of the file itself may be near the system's limit
    part, old = (os.path.join(os.path.dirname(p), f".{uuid.uuid4().hex[:8]}.moving") for p in (dst, src))
    folder = os.path.isdir(src)
    try:
        shutil.copytree(src, part) if folder else shutil.copy2(src, part)
        _patiently(os.rename, part, dst)
        try:
            _patiently(os.rename, src, old)
        except OSError:
            shutil.rmtree(dst) if folder else os.remove(dst)
            raise
    except BaseException:
        shutil.rmtree(part, ignore_errors=True) if folder else os.path.lexists(part) and os.remove(part)
        raise
    with contextlib.suppress(OSError):
        shutil.rmtree(old) if folder else _patiently(os.remove, old)


def _session_id(text):
    try:
        return tracker_move._session_ids([text])[0]
    except ValueError:
        raise Refused(f"not a full session ID: {_clean(text, 60)}") from None


def folder_key(path):
    """tracker.project_key. A longer name than MAX_KEY is cut and hashed by Claude Code in a way we do not know."""
    key = t.project_key(path)
    if len(key) > MAX_KEY:
        raise Refused(f"the folder path is too long to move a session to or from: {path}")
    return key


def copies(sid, sources):
    """[(profile, transcript path)] of every copy of the session Claude Code could resume here."""
    return [(s, f) for s in sources
            for f in sorted(glob.glob(os.path.join(glob.escape(s["dir"]), "projects", "*", sid + ".jsonl")))]


def put_away_copies(sid, sources):
    """Transcripts an earlier move-out put away here, oldest first."""
    return sorted((f for s in sources
                   for f in glob.glob(os.path.join(glob.escape(s["dir"]), KEEP, "out-*", sid + ".jsonl"))),
                  key=lambda f: os.path.basename(os.path.dirname(f)))


def _note_down(away, facts):
    with open(os.path.join(away, "moved.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f)


def _noted(away):
    """What move_out noted down in away; {} when it cannot be read."""
    try:
        with open(os.path.join(away, "moved.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _holds_session(away, sid):
    return any(os.path.lexists(os.path.join(away, n)) for n in (sid, sid + ".jsonl"))


def _remove_pack(packs, ref):
    """"" or a line about a pack that is still in the synced folder: it holds the whole conversation."""
    try:
        _patiently(packs.remove, ref)
    except (OSError, ValueError) as e:
        return f"The pack could not be deleted from the synced folder ({type(e).__name__}); delete it there: {ref}"
    return ""


def _clean_up(sid, sources, packs, offered):
    """Remove what a move_out that was killed left behind: its pack in the synced folder and its folder here. Never a
    folder that holds the session, nor the pack of an offer that stands."""
    out = []
    for s in sources:
        for away in glob.glob(os.path.join(glob.escape(s["dir"]), KEEP, f"out-*-{sid[:8]}")):
            d = _noted(away)
            if d.get("id") != sid or _holds_session(away, sid) or d.get("pack") == offered:
                continue
            why = _remove_pack(packs, d.get("pack"))
            if why:
                out.append(why)
            else:
                _drop(away)
    return out


def _drop(away):
    """Remove an out-folder with the files move_out makes. Never by rmtree: anything else in it is the session."""
    with contextlib.suppress(OSError):
        pack = os.path.join(away, "pack.zip")
        for p in (pack, *glob.glob(glob.escape(pack) + ".*.part"), os.path.join(away, "moved.json")):
            if os.path.lexists(p):
                _patiently(os.remove, p)
        os.rmdir(away)


def running(sources):
    """[(session id, folder)] of the Claude Code sessions open now, also in folders the tracker ignores."""
    out = []
    for s in sources:
        for f in glob.glob(os.path.join(glob.escape(s["dir"]), "sessions", "*.json")):
            try:
                with open(f, encoding="utf-8") as fh:
                    d = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and isinstance(d.get("pid"), int) and isinstance(d.get("sessionId"), str) \
                    and ALIVE(d["pid"], t.from_ms(d.get("startedAt"))) is True:
                out.append((d["sessionId"].lower(), str(d.get("cwd") or "")))
    return out


def relation(local, incoming):
    """same | behind (local is the start of incoming) | ahead | split. A transcript only grows at its end."""
    a, b = os.path.getsize(local), os.path.getsize(incoming)
    left = min(a, b)
    with open(local, "rb") as x, open(incoming, "rb") as y:
        while left:
            n = min(left, 1 << 20)
            if x.read(n) != y.read(n):
                return "split"
            left -= n
    return "same" if a == b else "behind" if a < b else "ahead"


def claude_version():
    """"2.1.358", or "" when it cannot be found out."""
    exe = shutil.which("claude")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                           creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.match(rb"\d+\.\d+\.\d+", r.stdout.strip())
    return m.group().decode() if m else ""


def _older(a, b):
    """Whether version a is older than b; False when either is unknown."""
    if not all(re.fullmatch(r"\d{1,6}(\.\d{1,6}){2}", v) for v in (a, b)):
        return False
    return [int(x) for x in a.split(".")] < [int(x) for x in b.split(".")]


# ---------------------------------------------------------------- git

def git(d, *args):
    """(exit code, output, error text)."""
    try:
        r = tracker_backup.git(d, *args, timeout=GIT_SECONDS)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"git {args[0]} could not run in {d}: {type(e).__name__}") from None
    return (r.returncode, r.stdout.decode("utf-8", "surrogateescape").rstrip("\r\n"),
            r.stderr.decode("utf-8", "replace").strip()[:300])


def git_out(d, *args):
    code, out, err = git(d, *args)
    if code:
        raise Refused(f"git {args[0]} failed in {d}: {err or code}")
    return out


def git_top(d):
    """The top folder of the repo d is in, or "" when it is in none. Any other git error is Refused, so a repo git will
    not read is never taken for a plain folder."""
    here = os.path.abspath(d)
    while not os.path.exists(os.path.join(here, ".git")):
        up = os.path.dirname(here)
        if up == here:
            return ""
        here = up
    return os.path.normpath(git_out(d, "rev-parse", "--show-toplevel"))


def address(url):
    """A git address as host/path, without login, port, scheme or .git: the same for ssh and https. "" for none."""
    url = (url or "").strip()
    m = re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*://(?:[^/@]*@)?(\[[^]]*\]|[^/:]*)(?::\d+)?/(.*)", url)
    if not m and not re.match(r"[A-Za-z]:[\\/]", url):
        m = re.fullmatch(r"(?:[^/@:]+@)?([^/:]+):(.+)", url)
    host, path = m.groups() if m else ("", url.replace("\\", "/"))
    path = re.sub(r"\.git$", "", path.strip("/") if host else path.rstrip("/"))
    return _clean(f"{host}/{path}" if host else path, 400).casefold()


def _on_origin(top, branch):
    """(commit of the branch on the remote itself, problem). The clone's own origin/<branch> can name a branch that was
    deleted there."""
    code, out, err = git(top, "ls-remote", "--heads", "origin", f"refs/heads/{branch}")
    if code:
        return "", f"origin could not be asked for its branches: {_clean(err, 200)}"
    return next((x.split("\t")[0] for x in out.splitlines() if x.endswith(f"\trefs/heads/{branch}")), ""), ""


def _status(top):
    """(changed, untracked, ignored) paths of the repo, as git status names them (a folder ends in /)."""
    changed, untracked, ignored = [], [], []
    parts = iter(git_out(top, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignored").split("\0"))
    for p in parts:
        if len(p) < 4:
            continue
        code, name = p[:2], p[3:]
        if "R" in code or "C" in code:
            next(parts, "")
        (untracked if code == "??" else ignored if code == "!!" else changed).append(name)
    return changed, untracked, ignored


def is_note(rel):
    """The files of a repo that travel when git does not track them. Never .claude/settings*.json: they can run
    commands and hold secrets."""
    first, _, rest = rel.rstrip("/").partition("/")
    first = first.lower()
    return first == ".gsd" or not rest and (first in NOTES or first.startswith("handoff") and first.endswith(".md"))


def repo_to_leave(top):
    """(git facts, problems, ignored) of the repo the session leaves. Problems: all work that would stay behind."""
    if not os.path.samefile(git_out(top, "rev-parse", "--absolute-git-dir"),
                            os.path.join(top, git_out(top, "rev-parse", "--git-common-dir"))):
        raise Refused("this session runs in a git worktree; only the main clone is supported")
    problems = []

    def problem(title, lines=()):
        shown = [_clean(x, 150) for x in lines]
        problems.append(title + "".join(f"\n      {x}" for x in shown[:10])
                        + (f"\n      and {len(shown) - 10} more" if len(shown) > 10 else ""))

    branch = git_out(top, "branch", "--show-current")
    head = git(top, "rev-parse", "--verify", "--quiet", "HEAD")[1]
    remote = git(top, "remote", "get-url", "origin")[1]
    if not branch or not head:
        problem("the repo is on no branch: switch to one")
    elif not _BRANCH.fullmatch(branch):
        problem(f"the branch name {_clean(branch, 80)} cannot be moved")
    if not remote:
        problem("the repo has no remote named origin, so its work cannot reach the other computer")
    else:
        code, _, err = git(top, "fetch", "--quiet", "origin")
        if code:
            problem(f"git fetch failed, so what is pushed cannot be checked: {_clean(err, 200)}")
    changed, untracked, ignored = _status(top)
    if changed:
        problem("uncommitted changes:", changed)
    new = [p for p in untracked if not is_note(p)]
    if new:
        problem("files git does not track yet (commit or delete them):", new)
    ahead = git_out(top, "log", "--branches", "--not", "--remotes", "--format=%h %S %s").splitlines()
    if ahead:
        problem("commits that are not pushed, on any branch:", ahead)
    elif branch and head and remote and not code:
        there, why = _on_origin(top, branch)
        if why:
            problem(why)
        elif not there:
            problem(f"branch {_clean(branch, 80)} is not on origin (never pushed, or deleted there): push it or switch "
                    "to another branch")
        elif there != head:
            problem(f"branch {branch} is not the same as origin/{branch}: pull or push it first")
    if git_out(top, "stash", "list"):
        problem("stashed changes (git stash list) would stay here")
    for line in git_out(top, "worktree", "list", "--porcelain").splitlines():
        w = line[9:] if line.startswith("worktree ") else ""
        if w and os.path.isdir(w) and not os.path.samefile(w, top) and git_out(w, "status", "--porcelain"):
            problem(f"uncommitted work in the worktree {w}")
    return {"remote": address(remote), "branch": branch, "head": head}, problems, ignored


# ---------------------------------------------------------------- packing

def _safe_name(name, sid):
    """Whether a pack may hold this file: a plain path of names every computer accepts, in one of the four places."""
    parts = name.split("/")
    for p in parts:
        if not p or p != p.rstrip(". ") or len(p) > 240 or _BAD_CHARS.search(p) or p.split(".")[0].lower() in _DEVICES:
            return False
    rest = "/".join(parts[1:])
    if parts[0] == "session":
        return rest == f"{sid}.jsonl" or parts[1:2] == [sid] and len(parts) > 2
    if parts[0] == "repo":
        return is_note(rest) and rest.lower() != ".gsd"
    return parts[0] == "memory" and bool(rest)


def _check_names(names, sid):
    if len(names) > MAX_FILES:
        raise Refused(f"more than {MAX_FILES} files")
    bad = next((n for n in names if not _safe_name(n, sid)), None)
    if bad is not None:
        raise Refused(f"a file name that cannot be moved: {_clean(bad, 150)}")
    if len({n.casefold() for n in names}) != len(names):
        raise Refused("two files whose names differ only in upper and lower case")


def _files(folder):
    """(relative path with /, path) of the plain files below folder; links are not followed."""
    for d, _, names in os.walk(folder):
        for n in sorted(names):
            p = os.path.join(d, n)
            if os.path.isfile(p) and not os.path.islink(p):
                yield os.path.relpath(p, folder).replace(os.sep, "/"), p


def _notes_of(top, is_git):
    """[(relative path, path)] of the notes in top that git does not track."""
    found = []
    for n in sorted(os.listdir(top)):
        p = os.path.join(top, n)
        if not is_note(n) or os.path.islink(p):
            continue
        if os.path.isfile(p):
            found.append((n, p))
        elif n.lower() == ".gsd":
            found += [(f"{n}/{r}", f) for r, f in _files(p)]
    if is_git and found:
        tracked = {x.casefold() for x in git_out(top, "ls-files", "-z").split("\0")}
        found = [(r, p) for r, p in found if r.casefold() not in tracked]
    return found


def _left_behind(top, ignored, notes, claude):
    """Names (never contents) of things that stay on this computer: ignored files, and places outside the project the
    notes mention."""
    out = [f"{n} (ignored by git{', build output' if n.rstrip('/').split('/')[-1].lower() in JUNK else ''})"
           for n in ignored if not is_note(n)]
    seen = set()
    for _, p in notes:
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read(1 << 20)
        for m in re.findall(r"""(?<![\w/\\])(?:[A-Za-z]:[\\/]|~[\\/])[^\s`"'<>|*?()\[\]]+""", text):
            place = os.path.normpath(os.path.expanduser(m.rstrip(".,;:")))
            if t.norm(place) not in seen and t.norm(place) != t.norm(top) \
                    and not t.norm(place).startswith(t.norm(top) + os.sep) and os.path.exists(place):
                seen.add(t.norm(place))
                out.append(f"{place} (named in the notes)")
    try:
        with open(os.path.join(claude, "settings.json"), encoding="utf-8") as f:
            if json.load(f).get("autoMemoryDirectory"):
                out.append("the memory folder set with autoMemoryDirectory")
    except (OSError, ValueError, AttributeError):
        pass
    out = [_clean(x, 200) for x in out]
    return out[:LEFT_MAX] + ([f"and {len(out) - LEFT_MAX} more"] if len(out) > LEFT_MAX else [])


def _session_folder(transcript):
    """The folder the session runs in here: the one in its transcript that gives its project folder's name. After a
    move the transcript also names the folder on the other computer. "" when none fits."""
    want, tried = os.path.basename(os.path.dirname(transcript)).casefold(), set()
    with open(transcript, "rb") as f:
        for line in f:
            if b'"cwd"' not in line:
                continue
            try:
                cwd = json.loads(line).get("cwd")
            except (ValueError, AttributeError, RecursionError):
                continue
            if isinstance(cwd, str) and cwd not in tried:
                tried.add(cwd)
                with contextlib.suppress(Refused):
                    if folder_key(cwd).casefold() == want:
                        return cwd
    return ""


def _earlier_ids(claude, sid, resumed=False):
    """The IDs this session had before /clear, newest first. One that was resumed later is a session of its own, so it
    is left out unless resumed."""
    events, _ = t.read_jsonl(os.path.join(claude, "session-events.jsonl"))
    s = t.fold(events, [], alive=lambda p, s: None, titles=lambda f: "")
    return [i for i in reversed(s[sid]["prev"] if sid in s else [])
            if tracker_move._SESSION.fullmatch(i) and (resumed or i not in s or s[i]["hidden"])]


def _marks(ids, wsl=True):
    """(the marks "hide" and "pin" on this session, a line to print or ""), as tracker.may_leave sees them: also under
    any ID it had before /clear, and in the WSL user's file. Refuses when they cannot be read: a session you hid must
    not arrive visible, and be sent to a hub from there."""
    missed = []
    try:
        state = t.mark_state(t.read_marks(wsl=wsl, missed=missed))
    except OSError as e:
        raise Refused(f"it is not known whether you hid this session: {e}") from None
    marks = [m for m in ("hide", "pin") if any("session:" + i in state[m] for i in ids)]
    return marks, UNREAD_WSL if missed and "hide" not in marks else ""


def _mark_to_carry(claude, sid, ids):
    """The park or done mark the session's row shows here, for the pack: {"intent", "at"[, "comment": {"id", "at",
    "text"}]}, or None. The comment is the one given to that /park or /close, as it reads now; one deleted on the page
    stays deleted."""
    r = t.row_of(claude, sid)
    if not r or r["intent"] not in ("park", "done"):
        return None
    mark = {"intent": r["intent"], "at": t.stamp(r["intent_at"])}
    try:
        lines = t.read_marks(wsl=False, bad=[])
    except OSError:
        return mark
    keys = {"session:" + i for i in ids}
    notes = [v for v in lines if v.get("key") in keys and isinstance(v.get("comment"), str)
             and isinstance(v.get("id"), str) and t._mark_time(v) >= r["intent_at"].timestamp() - 60]
    if not notes:
        return mark
    note = notes[-1]
    try:
        with open(t.shared_path("tracker-comments.json"), encoding="utf-8") as f:
            kept = json.load(f)
        now = [x for i in ids for x in kept.get(i, []) if x.get("id") == note["id"]]
    except (OSError, ValueError, AttributeError, TypeError):
        now = []
    if not now and any(v.get("taken") == note["id"] for v in lines):
        return mark
    comment = {"id": note["id"], "at": note.get("at"), "text": str(now[0].get("text") if now else note["comment"])}
    comment["text"] = comment["text"][:t.MAX_NOTE]
    if _mark_ok(dict(mark, comment=comment)):
        mark["comment"] = comment
    return mark


def _time_ok(v):
    if not isinstance(v, str) or len(v) > 40:
        return False
    try:
        at = t.parse_time(v)
        return bool(at) and 2000 <= at.year < 9999 and at.timestamp() > 0
    except (ValueError, OverflowError, OSError):
        return False


def _mark_ok(mark):
    """Whether the "mark" of a pack may go into this computer's files."""
    if not isinstance(mark, dict) or mark.get("intent") not in ("park", "done") or not _time_ok(mark.get("at")):
        return False
    c = mark.get("comment")
    if c is None:
        return True
    if not (isinstance(c, dict) and isinstance(c.get("id"), str) and re.fullmatch(r"[0-9a-f]{8,64}", c["id"])
            and _time_ok(c.get("at")) and isinstance(c.get("text"), str) and 0 < len(c["text"]) <= t.MAX_NOTE):
        return False
    return not any("\ud800" <= x <= "\udfff" for x in c["text"])


def _carry_mark(claude, cwd, record, m):
    """Write the park or done mark that came with a session that has arrived, once. Its own time is kept: whether it is
    stale depends on what was typed after it."""
    mark = m.get("mark") if m else None
    if not mark:
        return
    sid, at = record["ids"][0], t.parse_time(mark["at"])
    file = os.path.join(claude, "session-intent.jsonl")
    if not any(i.get("session_id") == sid and i.get("intent") == mark["intent"] and t.parse_time(i.get("at")) == at
               for i in t.read_jsonl(file)[0]):
        t.append_json(file, {"at": mark["at"], "session_id": sid, "intent": mark["intent"], "name": "", "cwd": cwd,
                             "from": _clean(record["from_label"], 100), "offer": record["id"]})
    c = mark.get("comment")
    if c and not any(v.get("id") == c["id"] for v in t.read_marks(wsl=False, bad=[])):
        t.append_json(t.shared_path(t.MARKS_FILE),
                      {"at": c["at"], "key": "session:" + sid, "comment": c["text"], "id": c["id"]})


def _build(zip_path, items, manifest):
    """Write the pack; the manifest, last, holds the hash of every file as it was packed."""
    manifest["files"], total = {}, 0
    with zipfile.ZipFile(zip_path, "x", zipfile.ZIP_DEFLATED) as z:
        for name, src in items:
            info, h = zipfile.ZipInfo(name), hashlib.sha256()
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(src, "rb") as f, z.open(info, "w", force_zip64=True) as out:
                while block := f.read(1 << 20):
                    h.update(block)
                    out.write(block)
                    total += len(block)
            if total > MAX_BYTES:
                raise Refused(f"the session is larger than {MAX_BYTES >> 30} GB")
            manifest["files"][name] = h.hexdigest()
        data = json.dumps(manifest, ensure_ascii=True).encode()
        if len(data) > MAX_MANIFEST:
            raise Refused("the session has too many files")
        z.writestr("manifest.json", data)
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip():
            raise Refused("the pack did not verify")


# ---------------------------------------------------------------- move-out

def _never_ran(claude, sid, transcript):
    """(whether it moved in and nothing has run it here since, the folder it was listed in)."""
    r = t.row_of(claude, sid)
    arrived = r and r["arrived"]
    try:   # the arrival's line is written after the conversation is in place, and its time is cut to whole seconds
        still = bool(arrived) and os.path.getmtime(transcript) <= arrived["at"].timestamp() + 2
    except OSError:
        still = False
    return still, r["cwd"] if arrived else ""


def _in_use(changed, every, sources):
    """("open", 0), ("quiet", when it will have been quiet) or ("", 0): whether the session whose transcript changed
    at `changed` may still be running here."""
    if any(i in every for i, _ in running(sources)):
        return "open", 0
    return ("quiet", changed + QUIET_SECONDS) if time.time() - changed < QUIET_SECONDS else ("", 0)


def in_use(sid, every):
    """_in_use() for a job that waits to call move_out. ("", 0) when the session is not exactly once here: move_out
    says why."""
    sources = t.profiles()[0]
    found = copies(sid, sources)
    try:
        changed = os.stat(found[0][1]).st_mtime if len(found) == 1 else None
    except OSError:
        changed = None
    if changed is None:
        return "", 0
    if _never_ran(found[0][0]["dir"], sid, found[0][1])[0]:
        changed = 0   # only its files were written just now
    return _in_use(changed, every, sources)


def continued_by(sid):
    """The sessions that went on from this one with /clear, here."""
    out = []
    for source, _ in copies(sid, t.profiles()[0]):
        events, _bad = t.read_jsonl(os.path.join(source["dir"], "session-events.jsonl"))
        found = t.fold(events, [], alive=lambda p, s: None, titles=lambda f: "")
        out += [i for i, r in found.items() if i != sid and sid in r["prev"]]
    return sorted(set(out))


def _refuse_moved(found, sid, sources):
    """A session that waits for another profile, or goes on there, is not moved out: the page's words. Asked of the
    copy in the profile it was in, before the two copies of one that waits are counted; one that went on in both
    profiles is left to that count."""
    records = t.read_switches()[0]
    alive = any(i == sid for i, _ in running(sources))
    for source, _ in found:
        start = (t.row_of(source["dir"], sid) or {}).get("start")
        row = {"id": sid, "profile": source["label"], "prev": _earlier_ids(source["dir"], sid), "start": start,
               "state": "running" if alive else ""}
        if len(found) == 1 or t.switch_role(row, records)[0] == "waiting":
            why = t.switch_refusal(row, records)
            if why:
                raise Refused(why)


def _look(s, sid, folder):
    """The session as move_out sees it. Refused for what waiting cannot change, apart from the repo's state."""
    store, packs = stores(s)
    sources = t.profiles()[0]
    found = copies(sid, sources)
    if not found:
        raise Refused(f"session {sid} is not in this computer's list"
                      + ("; it was moved out before (move-out --cancel brings it back while no other computer has "
                         "taken it)" if put_away_copies(sid, sources) else ""),
                      ["it is not in this computer's list any more"])
    _refuse_moved(found, sid, sources)
    if len(found) > 1:
        where = sorted({x["label"] for x, _ in found if x["label"]})
        why = f"it is in more than one profile here ({', '.join(where)}), so it cannot be moved out" \
            if len(where) > 1 else "there are several copies of this session here"
        raise Refused("there are several copies of this session: " + ", ".join(f for _, f in found), [why])
    source, transcript = found[0]
    claude, project = source["dir"], os.path.dirname(transcript)
    # one that never ran here: its conversation names only the other computer's folder
    cwd = os.path.abspath(folder) if folder else _session_folder(transcript) or _never_ran(claude, sid, transcript)[1]
    if not cwd or not os.path.isdir(cwd):
        why = f"the session's folder {cwd or 'is not known'}{' is not there' if cwd else ''}"
        raise Refused(why + "; name it with --folder", [why])
    if folder_key(cwd).casefold() != os.path.basename(project).casefold():
        raise Refused(f"the session does not belong to {cwd}")

    ids = [sid] + _earlier_ids(claude, sid)
    work = _was_work(s, source, transcript, ids)
    h = store.holder(ids)
    if h["record"]:
        ids += [i for i in h["record"]["ids"] if i not in ids]
    if h["state"] == "offered":
        raise Refused(f"it is already offered by {h['record']['from_label']}")
    if h["state"] == "held" and h["machine"] != s["id"]:
        raise Refused("another computer has moved this session in; work in this copy would be a second version of it")
    if h["state"] in ("split", "unknown"):
        raise _unclear(h["state"])

    every = ids + _earlier_ids(claude, sid, resumed=True)   # its window, and a hide, may go by any of them
    return types.SimpleNamespace(store=store, packs=packs, sources=sources, source=source, transcript=transcript,
                                 claude=claude, project=project, cwd=cwd, ids=ids, holder=h, every=every, work=work)


def _born(transcript):
    """When the conversation began, for one the hook lines do not have; None when that cannot be told. One made from a
    copy begins with the old one's lines and their times."""
    if t.made_from(transcript):
        return None
    for line in t.transcript_head(transcript):
        if b'"timestamp"' in line:
            with contextlib.suppress(ValueError, RecursionError, AttributeError):
                at = json.loads(line).get("timestamp")
                if isinstance(at, str):
                    return t.parse_time(at)
    return None


def _lineage_row(source, sid, transcript):
    """The session as tracker.switch_origins asks about it."""
    r = t.row_of(source["dir"], sid) or {}
    return {"id": sid, "prev": _earlier_ids(source["dir"], sid, resumed=True), "source_dir": source["dir"],
            "project": os.path.basename(os.path.dirname(transcript)), "first": r.get("first") or _born(transcript)}


def _was_work(s, source, transcript, ids):
    """Whether a session in a personal profile was ever in one that is not, by the moves between profiles
    (tracker.switch_origins): it then moves as work. Refused while such a move of it is not over, when you hid it or
    where it came from, and when it cannot be known."""
    records, unreadable = t.read_switches()
    personal = source["label"].casefold() in s["personal"]
    if unreadable:   # then neither where it has been nor whether it came from a hidden session is known
        if personal or source["label"] and _hides():
            raise Refused(f"{unreadable}, so it is not known whether this session was in a work profile or came from "
                          "one you hid")
        return False
    busy = next((x for x in records if t.switch_active(x) and {x["id"], x["new_id"]} & set(ids)), None)
    if busy:
        why = f"it is being moved to the profile {busy['to']}: finish or stop that first"
        raise Refused(why)
    row = _lineage_row(source, ids[0], transcript)
    origins = t.switch_origins(row, records)
    if not origins:
        return False
    _refuse_hidden(row, origins)
    maybe = [x for x, sure in origins if not sure]
    if personal and maybe:
        raise Refused(_unknown_origin(_doubtful(origins)))
    return personal and any(x[k].casefold() not in s["personal"] for x, _ in origins for k in ("from", "to"))


def _hides():
    try:
        return set(t.mark_state(t.read_marks())["hide"])
    except OSError as e:
        raise Refused(f"it is not known whether you hid this session: {e}") from None


def _refuse_hidden(row, origins):
    """A session that was moved between profiles, or may have been, and is hidden does not go on to another computer:
    under the ID it has here there may be no hide to take along."""
    hidden = _hides()
    own = t.is_hidden_row(row, hidden)
    if not own and not t.hidden_source(origins, hidden):
        if not t.wsl_marks_known() and any(t.switch_uncarried(x) for x, _ in origins):
            raise Refused("WSL's hides cannot be read, so it is not known whether you hid this session in the profile "
                          "it came from: start WSL and try again")
        return
    sure = [x for x, sure in origins if sure]
    if sure:
        what = "you hid this session" if own else "it goes on from a session you hid"
        raise Refused(f"{what} (moved from the profile {sure[0]['from']}): show it first")
    what = "you hid this session" if own else "it may be the continuation of a session you hid"
    raise Refused(f"{what}: {_way_on(_doubtful(origins))} first, and show what is hidden")


def _doubtful(origins):
    """The move that causes the doubt, of tracker.switch_origins' answer: the one whose new session is still looked for,
    not one before it that is over."""
    unsure = [x for x, sure in origins if not sure]
    return next((x for x in reversed(unsure) if not x["new_id"] and x["copy"] == "there"), unsure[-1])


def _way_on(x):
    """What ends the doubt about the move x."""
    if x["state"] in ("refused", "back"):
        return f"remove the copy left in the profile {x['to']} ({t.switch_copy(x)} and the folder of that name)"
    return f"let the move to {x['to']} finish on the sessions page, or take it back there,"


def _unknown_origin(x):
    return (f"it may be a session made from a copy that was moved to {x['to']}, so it is not known whether it moves as "
            f"work: {_way_on(x)} first")


def _repo_and_marks(x):
    """(top folder, git facts, ignored, problems of the repo, marks, a line to print or "") of a looked-at session."""
    top, facts, problems, ignored = git_top(x.cwd), None, [], []
    if top:
        facts, problems, ignored = repo_to_leave(top)
    return (top, facts, ignored, problems, *_marks(x.every))


def _fix_first(kind, problems, shown=None):
    return kind("fix these first, then run the same command again:\n  - " + "\n  - ".join(problems), shown or problems)


def check(sid):
    """What can be known before the session is closed: every ID it goes by. Refused with all that waiting cannot fix."""
    x = _look(settings(moving=True), _session_id(sid), "")
    problems = _repo_and_marks(x)[3]
    if problems:
        raise _fix_first(Refused, problems)
    return x.every


@_alone
def move_out(sid, folder="", to="", to_label=""):
    """Pack the session, put the local copy away and offer it, to one computer when `to` names it. Returns the lines
    to print."""
    s, sid = settings(moving=True), _session_id(sid)
    if to and (not t.valid_machine_id(to) or to == s["id"]):
        raise Refused("that is not another computer")
    x = _look(s, sid, folder)
    store, packs, sources, source, h = x.store, x.packs, x.sources, x.source, x.holder
    transcript, claude, project, cwd, ids, every = x.transcript, x.claude, x.project, x.cwd, x.ids, x.every
    before = os.stat(transcript)

    def used(f):
        """Whether the session was used since `before`. After /clear its open window may still go by an earlier ID."""
        now = os.stat(f)
        return (now.st_size, now.st_mtime_ns) != (before.st_size, before.st_mtime_ns) \
            or any(i in every for i, _ in running(sources))

    busy = _in_use(0 if _never_ran(claude, sid, transcript)[0] else before.st_mtime, every, sources)[0]
    top, facts, ignored, repo, marks, unread = _repo_and_marks(x)
    if busy:
        first, shown = (("the session is open here: type /exit there",) * 2 if busy == "open" else
                        ("its transcript changed in the last 2 minutes: /exit the session, wait, and run this again",
                         "its transcript changed in the last 2 minutes"))
        raise _fix_first(Refused if repo else Used, [first, *repo], [shown, *repo])
    if repo:
        raise _fix_first(Refused, repo)

    top = top or cwd
    sub = os.path.relpath(os.path.realpath(cwd), os.path.realpath(top)).replace(os.sep, "/")
    sub = "" if sub == "." else sub
    rel = ""
    if s["projects"] and t.norm(top).startswith(t.norm(s["projects"]) + os.sep):
        rel = os.path.relpath(top, s["projects"]).replace(os.sep, "/")
    notes = _notes_of(top, bool(facts))
    memory = os.path.join(claude, "projects", folder_key(top), "memory")
    items = [(f"session/{sid}.jsonl", transcript)]
    items += [(f"session/{sid}/{r}", p) for r, p in _files(os.path.join(project, sid))]
    shared = [(f"memory/{r}", p) for r, p in _files(memory)] + [(f"repo/{r}", p) for r, p in notes]
    items += shared
    _check_names([n for n, _ in items], sid)
    name = _clean(t.shown_name(claude, sid, transcript, cwd), 200)
    kind = "personal" if source["label"].casefold() in s["personal"] and not x.work else "work"
    manifest = {"format": FORMAT, "packed": _pack_time(), "id": sid, "name": name, "kind": kind,
                "label": source["label"],
                "claude": claude_version(), "path": top, "rel": rel, "sub": sub, "git": facts, "marks": marks,
                "left": _left_behind(top, ignored, notes, claude)}
    mark = _mark_to_carry(claude, sid, every)   # a key of its own: a receiver that does not know it takes the pack
    if mark:
        manifest["mark"] = mark

    left_over = _clean_up(sid, sources, packs, "")
    away = os.path.join(claude, KEEP, f"out-{_stamp()}-{sid[:8]}")
    os.makedirs(away)
    pack, ref, put = os.path.join(away, "pack.zip"), packs.new_ref(store.key_for(ids)), False
    kept = os.path.join(away, sid + ".jsonl")
    again = "the session was used while it was being packed: /exit it and run this again"
    try:
        _build(pack, items, manifest)
        if used(transcript):
            raise Used(again, ["it was used while it was being packed"])
        size, sha = os.path.getsize(pack), _sha(pack)
        _note_down(away, {"id": sid, "transcript": transcript, "pack": ref,
                          "shared": {t.norm(p): manifest["files"][n] for n, p in shared}})
        packs.save(store.key_for(ids), pack, ref)
        packs.fetch(ref, pack)
        if _sha(pack) != sha:
            raise Refused(f"the pack did not arrive whole in {s['folder']}")
        os.remove(pack)
        _put_away(transcript, away)
        put = True
        if used(kept):   # the copy to the synced folder can take minutes
            raise Used(again, ["it was used while it was being packed"])
        record = store.offer({"ids": ids, "parent": h["record"]["id"] if h["record"] else "", "route": "office",
                              "profile": kind, "from": s["id"], "from_label": _clean(s["label"], 100), "to": to,
                              "to_label": _clean(to_label, 100) if to else "", "name": name, "pack": ref, "size": size,
                              "sha256": sha})
        if not record:
            raise Refused("another computer offered or took this session at the same moment")
    except BaseException as e:
        broken = [x for x in [_remove_pack(packs, ref)] if x]
        if put:
            try:
                _bring_back(kept, transcript)
            except OSError as e2:
                broken.append(f"The session could not be put back ({e2}); it is in {away}")
        if not broken and not _holds_session(away, sid):
            _drop(away)
        if broken:
            why = e.problems if isinstance(e, Refused) else [str(e)]
            raise Refused("\n".join([f"it failed: {e}", *broken]), ["it failed: " + "; ".join(why), *broken]) from e
        raise
    out = [f"Moved out: {name or sid} ({size // 1024} KB). It can no longer be resumed here; the old copy is in {away}",
           "Wait until your sync program says the folder is up to date before you shut this computer down.",
           f"On the other computer: python <clone>\\tracker.py session-pull {sid}",
           f"To take it back before that: python <clone>\\tracker.py move-out --cancel {sid}"]
    if unread:
        out.append(unread)
    if not facts:
        out.append(f"{top} is not a git repo: its files stay here, only the notes travel.")
    if manifest["left"]:
        out.append("Not in the pack (names only, nothing was opened):")
        out += [f"  {x}" for x in manifest["left"]]
    return out + left_over


def _unclear(state):
    return Refused(_not_clear(state), [_not_clear(state).replace("wait for the sync and run this again",
                                                                 "wait for the sync, then try again")])


def _not_clear(state):
    return ("its records are not complete here yet: wait for the sync and run this again" if state == "unknown" else
            "SPLIT: two computers acted on this session before they had synced, so two versions may exist. Nothing was "
            "changed. Compare the copies and keep one; they cannot be merged")


def _put_away(transcript, away):
    """Move the transcript and its session folder into away: both or neither. The transcript goes first: killed in
    between, the session is not in the list, and --cancel finds both. The other way round it could be packed again
    without its folder."""
    base = os.path.splitext(transcript)[0]
    target = os.path.join(away, os.path.basename(base))
    _move(transcript, target + ".jsonl")
    try:
        if os.path.isdir(base):
            _move(base, target)
    except BaseException as e:
        try:
            if os.path.isdir(target) and not os.path.lexists(base):   # stopped just after it moved
                _move(target, base)
            _move(target + ".jsonl", transcript)
        except OSError as e2:
            why = f"it failed ({e}), and the session could not be put back ({e2}). It is in {away}"
            raise Refused(f"{why}. Get it back with: python <clone>\\tracker.py move-out --cancel "
                          f"{os.path.basename(base)}", [why]) from e
        raise


def _bring_back(kept, transcript):
    """The reverse of _put_away. The transcript goes last, so a half restored session cannot be resumed."""
    os.makedirs(os.path.dirname(transcript), exist_ok=True)
    source, target = os.path.splitext(kept)[0], os.path.splitext(transcript)[0]
    if os.path.lexists(transcript):
        raise FileExistsError(f"{transcript} already exists")
    if os.path.isdir(source) and not os.path.lexists(target):   # there: a move to another drive was killed at its end
        _move(source, target)
    _move(kept, transcript)


@_alone
def cancel(sid):
    """Take back a session that no other computer has taken. Also the way back after a crash in move_out."""
    s, sid = settings(), _session_id(sid)
    store, packs = stores(s)
    sources = t.profiles()[0]
    h = store.holder([sid])
    if h["state"] == "offered":
        if h["record"]["from"] != s["id"]:
            raise Refused(f"it was offered by {h['record']['from_label']}, not by this computer")
        if h["claimed_by"]:
            raise Refused("another computer is moving it in now")
    elif h["state"] in ("split", "unknown"):
        raise _unclear(h["state"])
    elif h["state"] == "held" and h["machine"] != s["id"]:
        raise Refused("another computer has already moved it in")
    if h["state"] == "offered":
        sid = h["record"]["ids"][0]   # sid may be an ID from before /clear
    here, kept = copies(sid, sources), put_away_copies(sid, sources)
    if not here:
        if not kept:
            raise Refused(f"no copy of session {sid} was put away on this computer")
        transcript = _noted(os.path.dirname(kept[-1])).get("transcript")
        if not isinstance(transcript, str):
            raise Refused(f"where the session was is not known; its copy is {kept[-1]}")
    elif h["state"] != "offered":
        raise Refused("\n".join(["it is in this computer's list already", *_clean_up(sid, sources, packs, "")]))
    if h["state"] == "offered" and not store.cancel(h["record"], s["id"]):
        raise Refused("the offer could not be taken back")
    if not here:
        _bring_back(kept[-1], transcript)
    out = ["Taken back: the session is in this computer's list again.",
           "If another computer took it before this synced, session-pull there will say SPLIT; keep one copy."]
    if h["state"] == "offered":
        out += [x for x in [_remove_pack(packs, h["record"]["pack"])] if x]
    return out + [x for x in _clean_up(sid, sources, packs, "") if x not in out]


# ---------------------------------------------------------------- notes: which version stays

def _last_shared(ids, sources):
    """{path: hash} of the notes as they were when this session last left this computer: the version the other
    computer's work started from. Another session's moves say nothing about that, so they do not count."""
    kept = [f for i in ids for f in put_away_copies(i, sources)]
    newest = max((os.path.dirname(f) for f in kept), key=os.path.basename, default="")
    shared = _noted(newest).get("shared") if newest else None
    return shared if isinstance(shared, dict) else {}


def _landed_file():
    return os.path.join(t.default_home(), KEEP, "landed.json")


def _landed():
    """{machine id: {path: [hash, packed]}}: the notes as they last came from each computer, and when it packed them
    by its own clock."""
    try:
        with open(_landed_file(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save_landed(sender, hashes, packed):
    """Losing this only means that more files are kept side by side next time."""
    d = _landed()
    mine = d.setdefault(sender, {})
    for p, h in hashes.items():
        if packed >= _from(mine, p)[1]:
            mine[t.norm(p)] = [h, packed]
    tmp = _landed_file() + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=0)
        t._replace_retry(tmp, _landed_file())
    except OSError as e:
        t.log(f"session move: cannot write {_landed_file()}: {e}")


def _from(notes, path):
    v = notes.get(t.norm(path)) if isinstance(notes, dict) else None
    return v if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int) else ["", 0]


def _bases(dest, shared, notes, packed):
    """(the hashes of this note the sending computer is known to have had, whether this pack is older than what already
    came from there)."""
    last, at = _from(notes, dest)
    return {h for h in (last, shared.get(t.norm(dest))) if h}, packed < at


def _choice(dest, incoming_hash, bases, older=False):
    """write | same | replace | keep | conflict, for a memory or note file: compared with the versions both computers
    are known to have had. A note from an older pack never replaces one, and when both are such versions it is not
    known which is the later one."""
    if not os.path.lexists(dest):
        return "write"
    if not os.path.isfile(dest) or os.path.islink(dest):
        return "conflict"
    local = _sha(dest)
    if local == incoming_hash:
        return "same"
    if incoming_hash in bases:
        return "keep" if older or local not in bases else "conflict"
    return "replace" if local in bases and not older else "conflict"


def _union(ours, theirs):
    """MEMORY.md of both computers: our lines, then theirs that we lack."""
    with open(ours, encoding="utf-8", errors="surrogateescape", newline="") as f:
        a = f.read()
    with open(theirs, encoding="utf-8", errors="surrogateescape", newline="") as f:
        b = f.read().splitlines()
    have = {x.strip() for x in a.splitlines()}
    extra = [x for x in b if x.strip() and x.strip() not in have]
    return a + ("\n" if a and extra and not a.endswith("\n") else "") + "".join(x + "\n" for x in extra)


# ---------------------------------------------------------------- session-pull

def waiting(store, me):
    """The offers this computer may move in."""
    return [h for h in store.list() if may_take(h, me)]


def may_take(h, me):
    """Whether this computer may move in what a holder() answer offers. Its own offers are left out: move-out --cancel
    brings those back."""
    return h["state"] == "offered" and h["record"]["from"] != me and h["record"]["to"] in ("", me) \
        and h["claimed_by"] in ("", me)


# ---------------------------------------------------------------- a move in that was cut off

def _starts_with(path, size, sha256):
    """Whether the file begins with exactly these size bytes. Nothing after them is read."""
    h, left = hashlib.sha256(), size
    with open(path, "rb") as f:
        while left:
            block = f.read(min(left, 1 << 20))
            if not block:
                return False
            h.update(block)
            left -= len(block)
    return h.hexdigest() == sha256


def cut_off(store, record, me, sources):
    """What the records and the conversation here say about this computer's unfinished move in of this offer. The one
    answer for the finish, release() and tracker_check. Returns (word, copies here, landed record):
    ""          nothing says that the conversation was about to be put in place
    "missing"   it was, and there is no conversation here
    "same"      what was sent is here, not a byte more
    "continued" what was sent is here, with more after it
    "different" what is here is not what was sent, or there are several copies"""
    landed, here = store.landing(record, me), copies(record["ids"][0], sources)
    if not landed:
        return "", here, None
    if not here:
        return "missing", here, landed
    if len(here) > 1 or not _starts_with(here[0][1], landed["size"], landed["sha256"]):
        return "different", here, landed
    return "same" if os.path.getsize(here[0][1]) == landed["size"] else "continued", here, landed


def _list_here(claude, transcript, cwd, record, since):
    """Put a session that arrived in this computer's list, before it is started here for the first time: a start and an
    end in the profile's session-events.jsonl, written together. Nothing when that was done for this offer, or the
    session is open or was started here since `since`: then the hook has made its row."""
    file, sid = os.path.join(claude, "session-events.jsonl"), record["ids"][0]
    since = t.parse_time(since)
    for e in t.read_jsonl(file)[0]:
        if isinstance(e, dict) and e.get("session_id") == sid and e.get("event") == "start":
            at = t.parse_time(e.get("at"))
            if e.get("offer") == record["id"] or e.get("source") != "moved" and since and at and at >= since:
                return
    if any(i == sid for i, _ in running(t.profiles()[0])):
        return
    line = {"at": t.stamp(), "session_id": sid, "cwd": cwd, "pid": 0, "offer": record["id"]}
    start = dict(line, event="start", source="moved", entrypoint="cli", transcript=transcript,
                 **{"from": _clean(record["from_label"], 100)})
    own, _, _, made = t.transcript_facts(transcript)
    offered = t.strip_done(_clean(record["name"], 200))
    # the offered name only when the conversation does not say it: as a start name it would outlast a later title
    title = t.strip_done(own) or ("" if offered in (made, t.folder_name(cwd, sid)) else offered)
    if title:
        start["name"] = title
    end = dict(line, event="end", reason="moved_in")
    t.append_line(file, "".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n"
                                for x in (start, end)).encode("utf-8"))


def _manifest(packs, record):
    """(manifest, names) of the offer's pack, (None, []) when it is not here whole."""
    work = os.path.join(t.default_home(), KEEP, f"tmp-{_stamp()}-look")
    os.makedirs(work)
    try:
        pack = os.path.join(work, "pack.zip")
        packs.fetch(record["pack"], pack)
        if _sha(pack) != record["sha256"]:
            return None, []
        m, infos = _open_pack(pack, record["ids"][0])
        return m, list(infos)
    except (OSError, ValueError, zipfile.BadZipFile, RecursionError, Refused):
        return None, []
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _folders_of(s, m, transcript, folder):
    """(the project's top folder, the session's folder) of a transcript that is in place, "" for what cannot be known.
    A folder counts only when the transcript's project folder is named after it."""
    want = os.path.basename(os.path.dirname(transcript)).casefold()
    seen = _session_folder(transcript)
    if m:
        sub = m["sub"].split("/") if m["sub"] else []
        tops = [os.path.abspath(folder)] if folder else []
        with contextlib.suppress(Refused):
            tops.append(_target_folder(m, s, ""))
        if seen:
            tops.append(os.path.normpath(os.path.join(seen, *[".."] * len(sub))))
        for top in tops:
            cwd = os.path.join(top, *sub) if sub else top
            with contextlib.suppress(Refused):
                if folder_key(cwd).casefold() == want:
                    return top, cwd
    return "", seen


def _finish(s, store, packs, h, folder="", planned=None):
    """Finish this computer's move in of the holder() answer h, when the records say that only what comes after the
    conversation is missing: pull()'s lines, or None when there is nothing to finish. Refused, with nothing changed,
    when the conversation here is not the one that was sent."""
    record, me = h["record"], s["id"]
    if not record:
        return None
    sources, sid = t.profiles()[0], record["ids"][0]
    if h["state"] == "offered" and h["claimed_by"] == me:
        word, here, landed = cut_off(store, record, me, sources)
        if word in ("", "missing"):
            return None
        if word == "different":
            paths = ", ".join(f for _, f in here)
            why = f"the conversation here is not the one that was sent, so the move in is not finished: {paths}"
            raise Refused(f"{why}\nNothing was changed. Run: python tracker.py session-check {sid}",
                          [f"{why}. Nothing was changed. Press What happened? for what to do"])
        if not store.arrived(record, me, _clean(s["label"], 100)):
            raise Refused("its records are still syncing, or another computer took it: wait and try again")
    elif h["state"] == "held" and h["machine"] == me:
        here, landed = copies(sid, sources), store.landing(record, me)
        if not here or packs.size(record["pack"]) is None:   # no copy here: the pack may be the only one
            return None
    else:
        return None
    source, transcript = here[0]
    m, names = _manifest(packs, record)
    top, cwd = _folders_of(s, m, transcript, folder)
    resume = t.resume_cmd({"id": sid, "cwd": cwd, "host": "", "source_dir": source["dir"],
                           "with_profiles": bool(source["label"])})
    if cwd and landed:   # none: arrived by a version that wrote none, and was in use since
        if planned:
            planned(resume)
        try:
            _list_here(source["dir"], transcript, cwd, record, landed["at"] if landed else "")
            _carry_mark(source["dir"], cwd, record, m)
        except OSError as e:
            t.log(f"session move: not put in the list: {type(e).__name__}")
    if m and top:
        _after_notes(record["from"], m, names, top, source["dir"])
    left = [x for x in [_remove_pack(packs, record["pack"])] if x]
    if h["state"] == "held":   # it had arrived: only tidying was left
        return None
    name = _clean(m["name"] if m else record["name"], 200) or sid
    out = [f"Moved in: {name} from {record['from_label']}",
           "The move in was cut off and is finished now: it stopped as it finished, so what it had to say about your "
           f"notes is lost. Anything it replaced is under {os.path.join(source['dir'], KEEP)}"]
    out += left
    if not cwd:
        out.append("The folder to resume it in could not be worked out: run the command in the project's folder.")
    return out + ["Resume it (PowerShell): " + resume]


def _after_notes(sender, m, names, top, claude):
    """Note which versions of the notes came, and keep them out of git status: for a finished move in."""
    memory = os.path.join(claude, "projects", folder_key(top))
    hashes = {}
    for name in names:
        place, _, rel = name.partition("/")
        if place != "session":
            root = os.path.join(memory, "memory") if place == "memory" else top
            hashes[os.path.join(root, *rel.split("/"))] = m["files"][name]
    _save_landed(sender, hashes, m["packed"])
    with contextlib.suppress(Refused, OSError):
        if m["git"]:
            _exclude(top, {n.split("/")[1] for n in names if n.startswith("repo/")})


@_alone
def finish(ids, planned=None):
    """_finish() for the page server's job that was at work when the server ended."""
    s = settings()
    store, packs = stores(s)
    return _finish(s, store, packs, store.holder(ids), planned=planned)


def _open_pack(path, sid):
    """(manifest, {name: ZipInfo}) of a pack whose hash is right, with every name checked."""
    with zipfile.ZipFile(path) as z:
        infos = {i.filename: i for i in z.infolist()}
        if len(infos) != len(z.infolist()):
            raise Refused("the pack holds a file twice")
        info = infos.pop("manifest.json", None)
        if info is None or info.file_size > MAX_MANIFEST:
            raise Refused("the pack has no usable list of files")
        m = json.loads(z.read(info))
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        raise Refused("the pack was made by another tracker version: update both computers")
    strings = all(isinstance(m.get(k), str) for k in ("name", "kind", "label", "claude", "path", "rel", "sub"))
    if not strings or type(m.get("packed")) is not int or m.get("id") != sid \
            or not isinstance(m.get("files"), dict) or set(m["files"]) != set(infos) \
            or f"session/{sid}.jsonl" not in infos or not isinstance(m.get("left"), list) \
            or not isinstance(m.get("marks"), list) or any(x not in ("hide", "pin") for x in m["marks"]):
        raise Refused("the pack does not hold what its list says")
    if "mark" in m and not _mark_ok(m["mark"]):
        raise Refused("the pack holds a park or done mark that cannot be used")
    _check_names(list(infos), sid)
    if sum(i.file_size for i in infos.values()) > MAX_BYTES:
        raise Refused(f"the pack unpacks to more than {MAX_BYTES >> 30} GB")
    for k in ("rel", "sub"):
        if m[k] and any(not p or p != p.rstrip(". ") or _BAD_CHARS.search(p) for p in m[k].split("/")):
            raise Refused("the pack names a folder that cannot be used")
    g = m.get("git")
    texts = isinstance(g, dict) and all(isinstance(g.get(k), str) for k in ("remote", "branch", "head"))
    if g is not None and not (texts and g["remote"] and _BRANCH.fullmatch(g["branch"]) and ".." not in g["branch"]
                              and _HEAD.fullmatch(g["head"])):
        raise Refused("the pack names a git branch or commit that cannot be used")
    return m, infos


def _target_profile(m, kind, s, sources, label):
    fits = [p for p in sources if ("personal" if p["label"].casefold() in s["personal"] else "work") == kind]
    if label:
        fits = [p for p in fits if p["label"].casefold() == label.casefold()]
    elif len(fits) > 1:
        fits = [p for p in fits if p["label"].casefold() == m["label"].casefold()] or fits
    if len(fits) == 1:
        return fits[0]
    names = ", ".join(p["label"] or "(no label)" for p in sources)
    what = f"this is a {kind} session and {'several profiles fit' if fits else 'no profile here fits'}"
    raise Refused(f"{what} (profiles here: {names}). Choose one with --profile, or say which are personal with "
                  "move-setup --personal <label>",
                  [what + (": choose one" if fits else ": set the personal profiles in Settings > Session move")],
                  [p["label"] for p in fits if p["label"]])


def _target_folder(m, s, folder):
    """The project's top folder on this computer. An existing folder, except one named with --folder for a project
    without git, which is made."""
    if folder:
        folder = os.path.abspath(folder)
        if not os.path.isdir(folder) and m["git"]:
            raise Refused(f"{folder} is not there. Clone {_clean(m['git']['remote'], 200)} into it first")
        return folder
    tries = [os.path.join(s["projects"], *m["rel"].split("/"))] if s["projects"] and m["rel"] else []
    # the same place as on the other computer; never a network path, which opening would connect to
    if re.match(r"[A-Za-z]:[\\/]" if os.name == "nt" else "/", m["path"]) and ".." not in m["path"]:
        tries.append(os.path.normpath(m["path"]))
    for d in tries:
        if os.path.isdir(d):
            return d
    what = f"Clone {_clean(m['git']['remote'], 200)} first, or name" if m["git"] else "Name"
    how = f"clone {_clean(m['git']['remote'], 200)}" if m["git"] else "make the folder"
    if tries:
        where = f"{how}{' to' if m['git'] else ''} {_clean(tries[0], 300)}"
    else:
        rel = f" as {_clean(m['rel'], 200)}" if m["rel"] else ""
        where = f"set the projects folder in Settings > Session move and {how} in it{rel}"
    raise Refused(f"the project folder is not on this computer (it was {_clean(m['path'], 200)}). {what} its folder "
                  "with --folder",
                  [f"the project folder is not on this computer (it was {_clean(m['path'], 200)}): {where}, then try "
                   "again"])


def _repo_to_enter(top, g, open_sessions):
    """Check that the repo can come to the session's branch without losing anything; returns whether it must change.
    Only fetches."""
    if not git_top(top) or not os.path.samefile(git_top(top), top):
        raise Refused(f"{top} is not a clone of {_clean(g['remote'], 200)}")
    if address(git(top, "remote", "get-url", "origin")[1]) != g["remote"]:
        raise Refused(f"{top} is a clone of another repo; the session belongs to {_clean(g['remote'], 200)}")
    changed, _, _ = _status(top)
    if changed:
        raise Refused(f"uncommitted changes in {top}: commit or discard them first")
    git_out(top, "fetch", "--quiet", "origin")
    branch, there = g["branch"], f"refs/remotes/origin/{g['branch']}"
    git_out(top, "check-ref-format", "--branch", branch)
    commit, why = _on_origin(top, branch)
    if why:
        raise Refused(why)
    if not commit or git(top, "rev-parse", "--verify", "--quiet", there)[0]:
        raise Refused(f"branch {branch} is not on the remote any more")
    if git(top, "merge-base", "--is-ancestor", g["head"], there)[0]:
        raise Refused(f"commit {g['head'][:9]}, where the session stopped, is not on origin/{branch}")
    local = git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[1]
    if local and git(top, "merge-base", "--is-ancestor", local, there)[0]:
        raise Refused(f"{top} has commits on {branch} that are not pushed: push them first")
    must = git_out(top, "branch", "--show-current") != branch or local != git_out(top, "rev-parse", there)
    if must and any(_within(c, top) for _, c in open_sessions if c):
        raise Refused(f"another Claude session is open in {top}, and its files would change: close it first")
    return must


def _within(path, folder):
    a, b = t.norm(os.path.realpath(path)), t.norm(os.path.realpath(folder))
    return a == b or a.startswith(b + os.sep)


@_alone
def pull(sid="", profile="", folder="", force=False, planned=None):
    """Move a waiting session in. Returns the lines to print: what was done, what the owner should know, and last the
    resume command. planned is told that command before anything here changes."""
    s = settings(moving=True)
    store, packs = stores(s)
    sid = _session_id(sid) if sid else ""
    finished, stuck = [], {}   # cut off move ins of this computer: finished now, or why one cannot be
    for h in store.list():
        ids = h["record"]["ids"] if h["record"] else []
        wanted = not sid or sid in ids
        try:
            lines = _finish(s, store, packs, h, folder if wanted else "", planned if wanted else None)
        except (Refused, OSError) as e:
            if isinstance(e, OSError):   # e.g. a transcript another program holds: it must not stop other sessions
                t.log(f"session move: a cut off move in was not finished: {type(e).__name__}")
                why = ("a move in that was cut off cannot be finished: a file of it cannot be read or written "
                       f"({type(e).__name__}). Close the program that uses it, then try again")
                e = Refused(why, [why])
            if sid in ids:
                raise e
            stuck[h["record"]["id"]] = e
            continue
        if lines:
            finished.append((ids, lines))
    mine = [x for ids, lines in finished if not sid or sid in ids for x in lines]
    if mine:
        return mine
    others = [f"Also finished a move in that was cut off: {lines[0]}" for _, lines in finished]
    found = [w for w in waiting(store, s["id"]) if w["record"]["id"] not in stuck]
    if not sid and not found and stuck:
        raise next(iter(stuck.values()))
    if sid:
        h = store.holder([sid])
        if h["state"] in ("split", "unknown"):
            raise _unclear(h["state"])
        if h["state"] == "offered" and h["record"]["from"] == s["id"]:
            raise Refused("this computer offered it; move-out --cancel brings it back")
        if h["state"] == "held" and h["machine"] == s["id"]:
            raise Refused("this computer has already moved it in")
        found = [w for w in found if sid in w["record"]["ids"]]
    if not found:
        raise Refused("no session is waiting here" + (" with that ID" if sid else "")
                      + ". Has the folder finished syncing? session-pull --list shows what is known",
                      ["it is not waiting here any more"])
    if len(found) > 1:
        raise Refused("several sessions are waiting; name one:\n" + "\n".join(
            f"  session-pull {w['record']['ids'][0]}   {w['record']['name']}" for w in found))
    record = found[0]["record"]
    sid, sources = record["ids"][0], t.profiles()[0]
    work = os.path.join(t.default_home(), KEEP, f"tmp-{_stamp()}-{sid[:8]}")
    os.makedirs(work)
    try:
        out = _pull(s, store, packs, record, sid, sources, work, profile, folder, force, planned)
        return out[:-1] + others + out[-1:]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _pull(s, store, packs, record, sid, sources, work, profile, folder, force, planned):
    pack = os.path.join(work, "pack.zip")
    try:
        packs.fetch(record["pack"], pack)
    except OSError as e:
        raise NotHere(f"the pack is not here yet ({type(e).__name__}): wait for the sync and run this again",
                      [f"the pack is not here yet ({type(e).__name__})"]) from None
    wrong = NotHere if os.path.getsize(pack) != record["size"] else Damaged if _sha(pack) != record["sha256"] else None
    if wrong:
        raise wrong("the pack is damaged or still syncing: wait and run this again",
                    ["the pack is damaged or still syncing"])
    m, infos = _open_pack(pack, sid)

    target = _target_profile(m, record["profile"], s, sources, profile)
    mine = claude_version()
    if _older(mine, m["claude"]) and not force:
        older = f"Claude Code here is {mine}, older than {m['claude']} on the other computer"
        raise Refused(f"{older}. Run: claude update (--force moves it in anyway)",
                      [older + ": run claude update, then try again"])
    top = _target_folder(m, s, folder)
    open_now = running(sources)
    if any(i in record["ids"] for i, _ in open_now):
        raise Refused("this session is open on this computer: /exit it first")

    # unpack to numbered files, so that no name from the pack is used until it has its place
    staged = {}
    with zipfile.ZipFile(pack) as z:
        for n, name in enumerate(infos):
            staged[name], h = os.path.join(work, f"{n:06}"), hashlib.sha256()
            with z.open(infos[name]) as f, open(staged[name], "xb") as out:
                while block := f.read(1 << 20):
                    h.update(block)
                    out.write(block)
            if h.hexdigest() != m["files"][name]:
                raise Refused("a file in the pack is not what its list says")
    transcript = staged[f"session/{sid}.jsonl"]
    here = copies(sid, sources)
    for f in [f for _, f in here] + put_away_copies(sid, sources):
        how = relation(f, transcript)
        if how in ("ahead", "split"):
            raise Refused(f"this computer has a {'NEWER' if how == 'ahead' else 'DIFFERENT'} version of this session: "
                          f"{f}\nNothing was changed. Keep one of the two; they cannot be merged")

    must = _repo_to_enter(top, m["git"], open_now) if m["git"] else False
    cwd = os.path.join(top, *m["sub"].split("/")) if m["sub"] else top
    projects = os.path.join(target["dir"], "projects")
    project, memory = (os.path.join(projects, folder_key(d)) for d in (cwd, top))

    resume = t.resume_cmd({"id": sid, "cwd": cwd, "host": "", "source_dir": target["dir"],
                           "with_profiles": bool(target["label"])})
    if planned:
        planned(resume)
    if store.claim(record, s["id"]) != "ok":
        raise Refused("another computer has just taken this session")
    undo, kept, replaced, landed = [], [], [], []
    keep = os.path.join(target["dir"], KEEP, f"in-{_stamp()}-{sid[:8]}")
    try:
        if must:
            _switch(top, m["git"]["branch"], undo)
        os.makedirs(cwd, exist_ok=True)
        for _, f in here:   # an older copy: only one may be left to resume
            _set_aside(f, keep, undo)
        shared, notes, hashes = _last_shared(record["ids"], sources), _landed().get(record["from"]), {}
        tracked = {x.casefold() for x in git_out(top, "ls-files", "-z").split("\0")} if m["git"] else set()
        for name in sorted(n for n in staged if not n.startswith("session/")):
            place, _, rel = name.partition("/")
            root = os.path.join(memory, "memory") if place == "memory" else top
            dest = os.path.join(root, *rel.split("/"))
            hashes[dest] = m["files"][name]
            _land_note(name, dest, root, staged[name], hashes[dest], _bases(dest, shared, notes, m["packed"]),
                       rel.casefold() in tracked and place == "repo", keep, undo, kept, replaced)
        final = os.path.join(project, sid)
        if os.path.lexists(final):
            _aside(final, os.path.join(keep, "replaced", "session-folder"), undo)
        os.makedirs(project, exist_ok=True)
        undo.append(lambda: shutil.rmtree(final, ignore_errors=True))
        for name in staged:
            if name.startswith(f"session/{sid}/"):
                _place(staged[name], os.path.join(final, *name.split("/")[2:]))

        def take_back():
            if os.path.lexists(final + ".jsonl"):
                _patiently(os.remove, final + ".jsonl")
            landed.clear()
        for mark in m["marks"]:   # before the session is in the list here, so it never shows, or is sent, unhidden
            t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line(mark, "session:" + sid, True))
        landed.append(final + ".jsonl")
        undo.append(take_back)
        undo.append(lambda: store.unland(record, s["id"]))   # undone first: it must not outlive a failed move in
        if not store.landed(record, s["id"], os.path.getsize(transcript), m["files"][f"session/{sid}.jsonl"]):
            raise Refused("its records are still syncing, or another computer took it: wait and try again")
        _place(transcript, final + ".jsonl")
        if _sha(final + ".jsonl") != m["files"][f"session/{sid}.jsonl"]:
            raise Refused("the transcript did not land whole")
        if not store.arrived(record, s["id"], _clean(s["label"], 100)):
            raise Refused("another computer moved this session in at the same moment, or its records are still syncing")
    except BaseException as e:
        broken = _undo(undo)
        if landed and _taken(store, record, s["id"]):
            with contextlib.suppress(OSError):
                store.release(record, s["id"])
            raise Refused(f"another computer has this session, and the copy here could not be removed. Delete it "
                          f"yourself and do not resume it: {landed[0]}\nCause: {e}; {'; '.join(broken)}. What "
                          f"was replaced is in {keep}") from e
        if landed:   # it can still be resumed here, so nobody else may take it
            why = (f"it failed ({e}), and the session could not be taken out of this computer's list again: "
                   f"{'; '.join(broken)}. No other computer can take it")
            raise Refused(f"{why} until you run: session-pull --release {sid}. What was replaced is in {keep}",
                          [f"{why}: try again here. What was replaced is in {keep}"]) from e
        store.release(record, s["id"])
        if broken:
            raise Refused(f"it failed ({e}), and not everything could be put back: {'; '.join(broken)}. "
                          f"What was replaced is in {keep}") from e
        raise

    try:
        _list_here(target["dir"], final + ".jsonl", cwd, record, t.stamp())
        _carry_mark(target["dir"], cwd, record, m)
    except OSError as e:
        t.log(f"session move: not put in the list: {type(e).__name__}")
    _save_landed(record["from"], hashes, m["packed"])
    out = [f"Moved in: {_clean(m['name'], 200) or sid} from {record['from_label']}"
           + (f", into profile {target['label']}" if target["label"] else "")]
    with contextlib.suppress(Refused, OSError):
        if m["git"]:
            _exclude(top, {n.split("/")[1] for n in staged if n.startswith("repo/")})
    # last, so that a move in cut off before here is finished from it
    out += [x for x in [_remove_pack(packs, record["pack"])] if x]
    if "hide" in m["marks"]:
        out.append("You hid this session on the other computer, so it is hidden here too (tick Hidden on the page).")
    else:
        with contextlib.suppress(OSError):   # never unhidden by itself: you may have hidden it here for a reason
            if any("session:" + i in t.mark_state(t.read_marks(wsl=False, bad=[]))["hide"] for i in record["ids"]):
                out.append("It is hidden on this computer from before (tick Hidden on the page to see or unhide it).")
    if replaced:
        out.append(f"Newer from the other computer (the old ones are in {keep}):")
        out += [f"  {x}" for x in replaced]
    if kept:
        out.append("Changed on both computers, so yours stayed. Compare them now:")
        out += [f"  {a}\n    the other version: {b}" for a, b in kept]
    if not m["git"]:
        out.append("The project is not a git repo: only its notes came along.")
    if m["left"]:
        out.append("Left on the other computer:")
        out += [f"  {_clean(x, 200)}" for x in m["left"][:LEFT_MAX + 1]]
    out.append("Resume it (PowerShell): " + resume)
    return out


def _taken(store, record, me):
    """Whether another computer is known to have, or to be taking, this session."""
    try:
        h = store.holder(record["ids"])
    except OSError:
        return False
    return h["state"] == "split" or h["state"] == "held" and h["machine"] != me \
        or h["state"] == "offered" and h["claimed_by"] not in ("", me)


def _switch(top, branch, undo):
    """Bring the repo to the branch as it is on origin; undo switches back. A fast-forward stays: nothing is lost."""
    was, head = git_out(top, "branch", "--show-current"), git(top, "rev-parse", "--verify", "--quiet", "HEAD")[1]
    if was != branch:
        new = bool(git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0])

        def back():
            git_out(top, "switch", "--quiet", *([was] if was else ["--detach", head]))
            if new and not git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0]:
                git_out(top, "branch", "--quiet", "-D", branch)
        if head:   # a clone with nothing checked out has no branch to go back to
            undo.append(back)
        git_out(top, "switch", "--quiet", *(["--create", branch, "--track", f"origin/{branch}"] if new else [branch]))
    git_out(top, "merge", "--ff-only", "--quiet", f"refs/remotes/origin/{branch}")


def _place(src, dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    _move(src, dest)


def _aside(path, kept, undo):
    """Move path to kept, and back again on undo."""
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    _move(path, kept)
    undo.append(lambda: _move(kept, path))


def _set_aside(transcript, keep, undo):
    n = len(undo)
    _aside(transcript, os.path.join(keep, "replaced", f"{n}.jsonl"), undo)
    if os.path.isdir(os.path.splitext(transcript)[0]):
        _aside(os.path.splitext(transcript)[0], os.path.join(keep, "replaced", str(n)), undo)


def _land_note(name, dest, root, src, sha, bases, tracked, keep, undo, kept, replaced):
    os.makedirs(root, exist_ok=True)
    if not _within(os.path.dirname(dest), root):   # a link in the target would lead out of the folder
        raise Refused(f"{dest} is behind a link")
    what = "conflict" if tracked else _choice(dest, sha, *bases)
    if what in ("same", "keep"):
        return
    if what == "conflict" and name == "memory/MEMORY.md" and os.path.isfile(dest):
        merged = src + ".merged"
        with open(merged, "x", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(_union(dest, src))
        src, what = merged, "replace"
    if what == "conflict":
        other = os.path.join(keep, "not-applied", *name.split("/"))
        os.makedirs(os.path.dirname(other), exist_ok=True)
        shutil.copyfile(src, other)
        kept.append((dest, other))
        return
    if what == "replace":
        _aside(dest, os.path.join(keep, "replaced", *name.split("/")), undo)
        replaced.append(dest)
    undo.append(lambda: os.path.lexists(dest) and _patiently(os.remove, dest))
    _place(src, dest)


def _undo(steps):
    broken = []
    for step in reversed(steps):
        try:
            step()
        except (OSError, Refused) as e:
            broken.append(str(e))
    return broken


def _exclude(top, names):
    """Keep the notes that came along out of git status, as on the computer they came from."""
    new = [n for n in sorted(names) if git(top, "check-ignore", "-q", "--", n)[0] == 1
           and git(top, "ls-files", "--error-unmatch", "--", n)[0]]
    if new:
        f = os.path.join(top, git_out(top, "rev-parse", "--git-path", "info/exclude"))
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n" + "".join("/" + re.sub(r"([\\\[\]!#])", r"\\\1", n) + "\n" for n in new))


@_alone
def release(sid):
    """Give up a move in that stopped half way, so that the session can be moved in elsewhere."""
    s, sid = settings(), _session_id(sid)
    store, packs = stores(s)
    h = store.holder([sid])
    if h["state"] != "offered" or h["claimed_by"] != s["id"]:
        raise Refused("this computer is not moving that session in")
    sources, undo, out = t.profiles()[0], [], []
    word, here, _ = cut_off(store, h["record"], s["id"], sources)
    if word in ("continued", "different"):
        why = "you went on with this session here" if word == "continued" \
            else "the conversation here is not the one that was sent"
        then = (f"Run: python tracker.py session-pull {sid}, which finishes the move in" if word == "continued" else
                "To give that copy up, move the file out of its folder yourself and run this again")
        raise Refused(f"{why}: {', '.join(f for _, f in here)}\nNothing was changed. {then}")
    if any(i in h["record"]["ids"] for i, _ in running(sources)):
        raise Refused("this session is open on this computer: /exit it first")
    for _, f in here:
        why = "" if word == "same" else _worked_on(f, packs, h["record"])
        if why:
            raise Refused(f"{why}: {f}\nNothing was changed. To give that copy up, move the file out of its folder "
                          "yourself and run this again")
    try:
        for source, f in here:   # it may have landed: it must not stay to be resumed
            keep = os.path.join(source["dir"], KEEP, f"in-{_stamp()}-{sid[:8]}")
            _set_aside(f, keep, undo)
            out.append(f"The copy that was here is in {keep}")
        store.release(h["record"], s["id"])
    except BaseException:
        _undo(undo)
        raise
    return ["Released: the session is waiting to be moved in again."] + out


def _worked_on(transcript, packs, record):
    """Why this copy must not be set aside: it is the packed conversation with more after it, or that is not known.
    "" when it holds nothing newer."""
    work = os.path.join(t.default_home(), KEEP, f"tmp-{_stamp()}-look")
    os.makedirs(work)
    try:
        pack, packed = os.path.join(work, "pack.zip"), os.path.join(work, "packed.jsonl")
        packs.fetch(record["pack"], pack)
        if _sha(pack) != record["sha256"]:
            return "the pack is damaged or still syncing, so it is not known whether this copy is newer"
        with zipfile.ZipFile(pack) as z, z.open(f"session/{record['ids'][0]}.jsonl") as f, open(packed, "wb") as out:
            shutil.copyfileobj(f, out)
        return "you went on with this session here" if relation(transcript, packed) == "ahead" else ""
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        return f"the pack cannot be read ({type(e).__name__}), so it is not known whether this copy is newer"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def listing():
    s = settings()
    label = {"split": "SPLIT", "unknown": "still syncing"}
    out = []
    for h in stores(s)[0].list():
        r = h["record"]
        if not r:
            out.append(f"{h['key']}  {label[h['state']]}")
        elif h["state"] == "held":
            out.append(f"{r['ids'][0]}  {'on this computer' if h['machine'] == s['id'] else 'on another computer'}"
                       f"  {r['name']}")
        else:
            where = "being moved in" if h["claimed_by"] else "waiting"
            out.append(f"{r['ids'][0]}  {where}, from {'this computer' if r['from'] == s['id'] else r['from_label']}"
                       f"  {r['name']}")
    return out or ["No session has been moved yet."]


# ---------------------------------------------------------------- the commands

USAGE = {
    "move-setup": "usage: python tracker.py move-setup [--folder <synced folder>] [--projects <folder>] "
                  "[--personal <profile label>]... | --personal none",
    "move-out": "usage: python tracker.py move-out <session id> [--folder <project folder>] | --cancel <session id>",
    "session-pull": "usage: python tracker.py session-pull [<session id>] [--profile <label>] "
                    "[--folder <project folder>] [--force] | --list | --release <session id>",
    "session-check": "usage: python tracker.py session-check [<session id>]",
}


def _parse(args, values, flags):
    """({option: value or True}, [other arguments]), or None when an argument is wrong. --personal may repeat."""
    got, rest, args = {}, [], list(args)
    while args:
        a = args.pop(0)
        if a in values:
            if not args or not args[0] or args[0].startswith("--") or a in got and a != "--personal":
                return None
            v = args.pop(0)
            got[a] = got.get(a, []) + [v] if a == "--personal" else v
        elif a in flags and a not in got:
            got[a] = True
        elif a.startswith("-"):
            return None
        else:
            rest.append(a)
    return got, rest


def _run(cmd, args):
    if cmd == "move-setup":
        p = _parse(args, ("--folder", "--projects", "--personal"), ())
        if p and not p[1]:
            o = p[0]
            new = setup(o.get("--folder"), o.get("--projects"), o.get("--personal"))
            personal = ", ".join(new.get("personal") or []) or "none (every session counts as work)"
            return [f"synced folder: {new.get('folder') or 'not set'}",
                    f"projects folder: {new.get('projects') or 'not set'}", f"personal profiles: {personal}"]
    elif cmd == "move-out":
        p = _parse(args, ("--folder", "--cancel"), ())
        if p and "--cancel" in p[0] and len(p[0]) == 1 and not p[1]:
            return cancel(p[0]["--cancel"])
        if p and "--cancel" not in p[0] and len(p[1]) == 1:
            return move_out(p[1][0], p[0].get("--folder", ""))
    elif cmd == "session-check":
        p = _parse(args, (), ())
        if p and len(p[1]) <= 1:
            import tracker_check   # here: it imports this module
            return tracker_check.text(tracker_check.report([_session_id(x) for x in p[1]]))
    else:
        p = _parse(args, ("--profile", "--folder", "--release"), ("--force", "--list"))
        alone = p and len(p[0]) == 1 and not p[1]
        if alone and "--list" in p[0]:
            return listing()
        if alone and "--release" in p[0]:
            return release(p[0]["--release"])
        if p and not {"--list", "--release"} & set(p[0]) and len(p[1]) <= 1:
            return pull(p[1][0] if p[1] else "", p[0].get("--profile", ""), p[0].get("--folder", ""), "--force" in p[0])
    return None


def main(cmd, args):
    """Exit code 0 done, 1 failed and undone, 2 refused or wrong arguments."""
    if not WINDOWS:
        print(f"{cmd} runs on Windows only for now.")
        return 2
    try:
        lines = _run(cmd, args)
    except Refused as e:
        print(f"REFUSED: {e}")
        return 2
    except (OSError, ValueError, zipfile.BadZipFile, RecursionError) as e:
        t.log(f"{cmd}: {e!r}")
        print(f"FAILED: {type(e).__name__}: {_clean(e, 400)}")
        return 1
    print("\n".join(lines) if lines else USAGE[cmd])
    return 0 if lines else 2
