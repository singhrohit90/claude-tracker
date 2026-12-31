"""Every test file imports this, so that no test reaches the real Claude folder in the user's home.

1. TRACKER_HOME of the test process is a throwaway folder. A test that changes it gets this one back afterwards, so a
   thread that outlives its test lands there too, not in ~/.claude.
2. A write below the real ~/.claude* by the test process is refused (PermissionError) and noted in the file
   TRACKER_TEST_REFUSED, which run_parallel.py reads at its end: the run then fails and names the files. The live page
   server and real sessions write there too; they are other processes, so nothing of theirs is noted.
"""
import atexit
import os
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

sys.addaudithook(_hook)

import tracker  # noqa: E402

if os.name == "nt":   # there an append is a Windows call of its own, which the hook does not see
    _append = tracker.append_line

    def _append_line(file, data):
        if inside_real(file):
            refuse(file)
        _append(file, data)

    tracker.append_line = _append_line
