"""Shared helpers of the backup tests: tests/test_backup_git.py, tests/test_backup_run.py and tests/test_backup_phone.py.

This file is not a test module (its name has no `test` prefix, so `unittest discover` never collects it); the test
files import it as `import backup_fixtures as bf`. It holds pure git and file helpers and uses the standard library
only: it never imports tracker or tracker_backup.

Every repo it makes lives under the temp folder the caller passes in, and the only remotes are local bare repos: no
network remote. Commits made here run git with IDENT in the environment, `-c commit.gpgSign=false commit --no-verify`
and `push --no-verify`, so a user's global signing setting or hooks never break a test. GIT_DIR, GIT_WORK_TREE and
GIT_INDEX_FILE are dropped from git's environment, so a test started from inside a git hook still works on its own
repos.
"""
import json
import os
import subprocess
import tempfile

IDENT = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}

_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _env():
    env = dict(os.environ, **IDENT)
    for name in _DROP:
        env.pop(name, None)
    return env


def _git(args, cwd=None, input=None):
    """git with check=True; the CompletedProcess with bytes stdout."""
    if isinstance(input, str):
        input = input.encode("utf-8")
    return subprocess.run(["git", *args], cwd=cwd, input=input, check=True, capture_output=True, env=_env())


def run_git(*args, cwd=None, input=None):
    """Run git with check=True and return its stdout as text (UTF-8, errors replaced; never the locale code page)."""
    return _git(args, cwd=cwd, input=input).stdout.decode("utf-8", errors="replace")


def make_remote(tmp, name="remote.git"):
    """A new bare repo <tmp>/<name> whose HEAD names main (set for this command only, never from the user's
    init.defaultBranch: a backup to an empty repo uses main, tracker_backup.data_branch); returns its path."""
    path = os.path.join(tmp, name)
    run_git("-c", "init.defaultBranch=main", "init", "-q", "--bare", path)
    return path


def make_clone(remote, path):
    """`git clone -q <remote> <path>`; returns path."""
    run_git("clone", "-q", remote, path)
    return path


def branch_of(clone):
    """The clone's current branch name (`symbolic-ref --short HEAD`): tests read the name, never assume it."""
    return run_git("-C", clone, "symbolic-ref", "--short", "HEAD").strip()


def write_machine(home, mid, label="", **extra):
    """Read-modify-write of <home>/tracker-machine.json: keeps every key already there and their order, sets `id`,
    `label` only when given, and each extra key. Makes home when missing. Returns the file's path."""
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, "tracker-machine.json")
    obj = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    obj["id"] = mid
    if label:
        obj["label"] = label
    obj.update(extra)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, indent=2) + "\n")
    return path


def remote_files(remote, ref="HEAD"):
    """Every file path in <ref> of the bare repo (`ls-tree -r --name-only`), as a list."""
    return run_git("--git-dir", remote, "ls-tree", "-r", "--name-only", ref).splitlines()


def remote_text(remote, spec):
    """`git show <spec>` of the bare repo as text."""
    return run_git("--git-dir", remote, "show", spec)


def remote_count(remote, ref):
    """`rev-list --count <ref>` of the bare repo as an int."""
    return int(run_git("--git-dir", remote, "rev-list", "--count", ref).strip())


def remote_blobs(remote):
    """The bytes of every blob reachable from every ref of the bare repo, as a list."""
    objects = run_git("--git-dir", remote, "rev-list", "--all", "--objects").splitlines()
    shas = [line.split()[0] for line in objects if line.strip()]
    if not shas:
        return []
    checked = run_git("--git-dir", remote, "cat-file", "--batch-check", input="\n".join(shas) + "\n").splitlines()
    blobs = []
    for line in checked:
        sha, kind = line.split()[:2]
        if kind == "blob":
            blobs.append(_git(["--git-dir", remote, "cat-file", "blob", sha]).stdout)
    return blobs


def work_files(clone):
    """Absolute paths of every file under the clone, the .git folder left out."""
    found = []
    for top, dirs, files in os.walk(clone):
        dirs[:] = [x for x in dirs if x != ".git"]
        found.extend(os.path.join(top, name) for name in files if not (top == clone and name == ".git"))
    return found


def _commit_and_push(clone, rels, message):
    run_git("-C", clone, "add", "--", *rels)
    run_git("-C", clone, "-c", "commit.gpgSign=false", "commit", "--no-verify", "-q", "-m", message)
    run_git("-C", clone, "push", "--no-verify", "-q", "origin", "HEAD")
    return run_git("-C", clone, "rev-parse", "HEAD").strip()


def _write_bytes(clone, rel, data):
    path = os.path.join(clone, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def push_from_other(remote, tmp, files, message="other machine"):
    """"Another machine pushed first": a fresh clone in a new folder under tmp writes files ({rel_path: text}, UTF-8,
    LF line ends, folders made), commits with IDENT and pushes its branch. Returns the remote tip it pushed."""
    clone = make_clone(remote, tempfile.mkdtemp(prefix="other-", dir=tmp))
    for rel, text in files.items():
        _write_bytes(clone, rel, text.replace("\r\n", "\n").encode("utf-8"))
    return _commit_and_push(clone, list(files), message)


def seed_v1(remote, tmp, readme_text):
    """Push the v1 layout (made-up content) from a fresh clone under tmp: the top-level session files, the legacy and
    comments files, wsl/session-events.jsonl, phone-view.png and README.md = readme_text. Every text has LF line ends
    and the image holds a NUL byte (so line-end conversion never touches it), so each returned value equals its
    committed blob. Returns {rel_path: bytes} of what it pushed."""
    files = {
        "session-events.jsonl": b'{"session": "s1", "event": "start"}\n{"session": "s1", "event": "stop"}\n',
        "session-intent.jsonl": b'{"session": "s1", "intent": "parked"}\n',
        "tracker-legacy.json": b'{"s1": {"name": "an old session"}}\n',
        "tracker-comments.json": b'{"s1": "a made-up note"}\n',
        "wsl/session-events.jsonl": b'{"session": "w1", "event": "start"}\n',
        "phone-view.png": _PNG_SIGNATURE + b"\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00",
        "README.md": readme_text.encode("utf-8"),
    }
    clone = make_clone(remote, tempfile.mkdtemp(prefix="v1-", dir=tmp))
    for rel, data in files.items():
        _write_bytes(clone, rel, data)
    _commit_and_push(clone, list(files), "v1 backup")
    return files
