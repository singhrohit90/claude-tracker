"""Every test file imports this, so that no test reaches the real Claude folder in the user's home.

1. TRACKER_HOME of the test process is a throwaway folder. A test that changes it gets this one back afterwards, so a
   thread that outlives its test lands there too, not in ~/.claude.
2. A write below the real ~/.claude* by the test process is refused (PermissionError) and noted in the file
   TRACKER_TEST_REFUSED, which run_parallel.py reads at its end: the run then fails and names the files. The live page
   server and real sessions write there too; they are other processes, so nothing of theirs is noted.
"""
import atexit
import contextlib
import os
import shlex
import shutil
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The real user folder, as the first test process saw it: a child of a test may run with a made-up one.
REAL = os.environ.setdefault("TRACKER_TEST_REAL", os.path.expanduser("~"))
REFUSED = "TRACKER_TEST_REFUSED"
_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT


def inside_real(path):
    """True when path is in a Claude folder of the real user (.claude, .claude-work, .claude.json, ...)."""
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, (str, os.PathLike)):
        return False
    base = os.path.normcase(os.path.join(os.path.abspath(REAL), ".claude"))
    return os.path.normcase(os.path.abspath(path)).startswith(base)


def refuse(path):
    record = os.environ.get(REFUSED)
    if record:
        try:
            with open(record, "a", encoding="utf-8") as f:
                f.write(os.path.basename(os.fsdecode(path)) + "\n")
        except OSError:
            pass
    raise PermissionError(f"a test may not write to the real Claude folder: {os.path.basename(os.fsdecode(path))}")


def _hook(event, args):
    if event == "open":
        path, mode, flags = args
        if (any(c in mode for c in "wax+") if isinstance(mode, str) else flags & _WRITE) and inside_real(path):
            refuse(path)
    elif event in ("os.remove", "os.rmdir", "os.mkdir"):
        if inside_real(args[0]) and not (event == "os.mkdir" and os.path.isdir(args[0])):
            refuse(args[0])
    elif event == "os.rename":
        for p in args[:2]:
            if inside_real(p):
                refuse(p)


if not os.environ.get("TRACKER_TEST_HOME"):
    _home = tempfile.mkdtemp(prefix="tracker-test-home-")
    atexit.register(shutil.rmtree, _home, True)
    os.environ["TRACKER_TEST_HOME"] = os.environ["TRACKER_HOME"] = _home
    os.environ.pop("CLAUDE_CONFIG_DIR", None)   # a run inside a work session

# 3. A git command that writes to the checkout under test (or to the clone a worktree belongs to) is refused the same
# way: the update code runs git on a folder it is given, and a test must give it a made-up one. A process the test
# starts is not covered; such a child gets TRACKER_UPDATE_CHECK=off, so no page server of a test looks for releases.
_GIT_READS = {"archive", "blame", "cat-file", "check-ignore", "describe", "diff", "for-each-ref", "grep", "log", "ls-files",
              "ls-remote", "ls-tree", "merge-base", "rev-list", "rev-parse", "show", "status", "symbolic-ref",
              "--version", "version"}


def _checkouts():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = [root]
    try:   # in a worktree .git is a file that points into the clone it belongs to, whose tags and refs are shared
        with open(os.path.join(root, ".git"), encoding="utf-8") as f:
            git_dir = f.read().partition("gitdir:")[2].strip()
        found.append(git_dir.replace("\\", "/").partition("/.git/")[0])
    except OSError:
        pass
    return [os.path.normcase(os.path.realpath(p)) for p in found if p]


CHECKOUTS = _checkouts()


def git_write_to_checkout(args, cwd):
    """True when argv args, run in cwd, is a git command that writes to a checkout of CHECKOUTS."""
    if isinstance(args, str):   # on Windows the audit event has the one command line, quoted
        try:
            args = shlex.split(args.replace(os.sep, "/"))
        except ValueError:
            return False
    if not isinstance(args, (list, tuple)) or not args:
        return False
    argv = [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else str(a) for a in args]
    if os.path.basename(argv[0]).lower() not in ("git", "git.exe"):
        return False
    folder, rest = os.fsdecode(cwd) if cwd else os.getcwd(), argv[1:]
    while rest and rest[0].startswith("-") and rest[0] != "--version":   # git's own options, before the command
        if rest[0] in ("-C", "--git-dir", "--work-tree", "-c"):
            if rest[0] != "-c" and len(rest) > 1:
                folder = os.path.join(folder, rest[1])
            rest = rest[2:]
        else:
            name, _, value = rest[0].partition("=")
            if name in ("--git-dir", "--work-tree"):
                folder = os.path.join(folder, value)
            rest = rest[1:]
    if not rest or rest[0] in _GIT_READS or rest[0] == "config" and any(a.startswith("--get") for a in rest):
        return False
    if rest[0] in ("init", "clone"):   # they write where their last word says
        folder = os.path.join(folder, rest[-1])
    folder = os.path.normcase(os.path.realpath(folder))
    # a folder below a checkout counts, unless it is a clone or a worktree of its own
    while not os.path.exists(os.path.join(folder, ".git")) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    return folder in CHECKOUTS


def _git_hook(event, args):
    if event == "subprocess.Popen" and git_write_to_checkout(args[1], args[2]):
        record = os.environ.get(REFUSED)
        if record:
            with contextlib.suppress(OSError), open(record, "a", encoding="utf-8") as f:
                f.write(f"git write: {args[1]}\n")
        raise PermissionError(f"a test may not run this git command on the real checkout: {args[1]}")


sys.addaudithook(_hook)
sys.addaudithook(_git_hook)
os.environ["TRACKER_UPDATE_CHECK"] = "off"   # no test server asks GitHub for releases

import tracker  # noqa: E402

if os.name == "nt":   # there an append is a Windows call of its own, which the hook does not see
    _append = tracker.append_line

    def _append_line(file, data):
        if inside_real(file):
            refuse(file)
        _append(file, data)

    tracker.append_line = _append_line
