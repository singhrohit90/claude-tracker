"""The backup's git steps (claude-tracker v2, phase 6).

run_backup in tracker.py copies this machine's files into machines/<id>/ of the backup clone; this module does the git
side of that: an OS lock so two backups never run in one clone at once, recovery of git lock files, a rebase or a
merge a killed run left behind, the choice of the data branch (one for every machine, also from a fresh clone of an
empty repo), the start-of-run sync with the remote data branch, the commit of an explicit file list, and the push,
which is fetched, rebased and pushed again once when another machine pushed first. The phone image lives apart from
the data: on one orphan branch per machine, phone-view-<id>, holding one commit with one file, replaced by a
force-push each time, so only the latest image is reachable and the history never grows by an image.

It never imports tracker or tracker_web (the standard library and the git command only). It never forces the data
branch (no --force, --force-with-lease or "+" push refspec; the only force is push_image's, on this machine's own
image branch), never pushes another machine's image branch, never fetches every branch (only
+refs/heads/<branch>:refs/remotes/origin/<branch>, never a pull), never stages a path it was not given (no add -A, no
folder), and never prompts or opens a window: a scheduled task runs it with nobody to answer. A rebase that stops is
always undone before a function returns or raises, so the clone is never left mid-rebase.

Every git call goes through git(): one list argv, no shell, GIT_TERMINAL_PROMPT=0, GCM_INTERACTIVE=0, GIT_EDITOR=true,
no console window on Windows, a timeout and gc.autoDetach=false (an automatic gc ends with its call). Commits,
rebases and pushes run with --no-verify and without signing, so a user's hooks or signing setup never stop a backup. Exit codes and the files git leaves in .git decide every branch,
never git's English messages; those only travel on in the failure texts. The constants below are read at call time,
so tests patch them.
"""
import contextlib
import os
import subprocess
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl

GIT_TIMEOUT = 120                      # seconds per git call
LOCK_FILE = "tracker-backup.lock"      # in <clone>/.git/
IMAGE_REF = "refs/tracker/phone-view"  # local only: the image commit this clone last pushed
UNPUSHED_REF = "refs/tracker/unpushed"  # local only: a clashing unpushed commit that sync set aside
IMAGE_FILE = "phone-view.png"
BUSY = "another backup is running"
CONFLICT = ("another machine changed the same file; the rebase stopped and was undone; the next backup writes this "
            "machine's files again")
SET_ASIDE = " (an unpushed backup that clashed with another machine's was set aside; this run writes the files again)"
REBASE_UNDONE = " (a rebase left by an earlier backup was undone)"
MERGE_UNDONE = " (a merge left by an earlier backup was undone)"
LOCKS_REMOVED = " (git lock files a stopped backup left were removed: {})"
LOCK_AGE = 2              # a git lock file older than LOCK_AGE x GIT_TIMEOUT is a leftover; a younger one may be live
LOCK_YOUNG = ("git may still be running in the backup clone (a git gc, or git you ran there): a git lock file is less "
              "than {1} seconds old: {0}; nothing was changed, the next backup tries again")
LOCK_STUCK = ("a git lock file in the backup clone cannot be deleted: {}; close the program that has it open (or "
              "delete it by hand when no git runs there) and back up again")
DEFAULT_BRANCH = "main"   # the data branch of a repo with no branch yet, the same on every machine
SEVERAL_BRANCHES = ("the backup repo has several branches and none is named main; in the clone run "
                    "git switch <the backup branch>")

_NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW; Python accepts only 0 off Windows
_ERR_MAX = 300            # characters of git's message kept in a failure text
_REBASE_DIRS = ("rebase-merge", "rebase-apply")
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "0", "GIT_EDITOR": "true"}
_GIT_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")   # would point git away from the clone given with -C
_GIT_CONFIG = ("-c", "gc.autoDetach=false")   # an auto gc never runs on in the background after its call


def image_branch(mid):
    """The remote branch that holds machine mid's phone image: a flat name, no slash."""
    return "phone-view-" + mid


def git(d, *args, input=None, timeout=GIT_TIMEOUT):
    """Run `git -C d -c gc.autoDetach=false <args>`: bytes in and out, never a prompt, an editor or a window, and an
    automatic gc runs inside the call instead of in the background, so no git outlives a run and holds a lock file
    the next one would find. Returns the CompletedProcess; callers read its returncode and decode its output with
    errors="replace"."""
    env = dict(os.environ, **_GIT_ENV)
    for name in _GIT_DROP:
        env.pop(name, None)
    return subprocess.run(["git", "-C", d, *_GIT_CONFIG, *args], input=input, capture_output=True, env=env,
                          timeout=timeout, creationflags=_NO_WINDOW if os.name == "nt" else 0)


def _out(r):
    return r.stdout.decode("utf-8", errors="replace").strip()


def _err(r):
    """git's message of a failed call: stderr, or stdout when stderr is empty, at most _ERR_MAX characters."""
    text = r.stderr.decode("utf-8", errors="replace").strip() or _out(r)
    return text[:_ERR_MAX]


def _in_git(d, name):
    return os.path.exists(os.path.join(d, ".git", name))


def _rebasing(d):
    return any(_in_git(d, name) for name in _REBASE_DIRS)


def _abort_rebase(d):
    """Undo a rebase in progress: abort (back to the commit before it); a folder abort cannot use is removed by quit."""
    r = git(d, "rebase", "--abort")
    if _rebasing(d):
        r = git(d, "rebase", "--quit")
    return r


@contextlib.contextmanager
def lock(d):
    """Hold the backup lock of the clone d (a byte lock on <d>/.git/tracker-backup.lock) for the with block. Raises
    RuntimeError(BUSY) at once when another process, or another lock() in this one, holds it. The operating system
    frees it when the holder ends, however it ends. An OSError opening the file propagates; the file is never
    deleted."""
    path = os.path.join(d, ".git", LOCK_FILE)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)   # its first byte, which need not exist
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(fd), os.stat(path)):   # deleted by hand: others lock a new file
                raise BlockingIOError
    except OSError:
        os.close(fd)
        raise RuntimeError(BUSY) from None
    try:
        yield
    finally:
        try:
            if os.name == "nt":   # Windows frees a closed file's lock only some time later
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def _lock_files(g):
    """The git lock files in the .git folder g, relative to it with /: every *.lock at its top (index.lock, HEAD.lock,
    packed-refs.lock, ORIG_HEAD.lock, REBASE_HEAD.lock, AUTO_MERGE.lock, config.lock, ...) except the backup's own
    LOCK_FILE, and every *.lock under refs/ (a branch with a slash has its lock in a subfolder). Sorted."""
    found = [n for n in os.listdir(g) if n.endswith(".lock") and n != LOCK_FILE and os.path.isfile(os.path.join(g, n))]
    for top, _, files in os.walk(os.path.join(g, "refs")):
        found += [os.path.relpath(os.path.join(top, n), g).replace(os.sep, "/") for n in files if n.endswith(".lock")]
    return sorted(found)


def _remove_locks(d):
    """Remove the lock files a git step that was stopped (timeout, task limit) left in <d>/.git (_lock_files). Only a
    file older than LOCK_AGE x GIT_TIMEOUT is a leftover: a younger one may belong to a git that still runs there (a
    gc an earlier git started, a git child the task limit did not stop, git the user runs), so then nothing is removed
    and RuntimeError(LOCK_YOUNG) names it. A file the system refuses to delete (on Windows, one another program has
    open) raises RuntimeError(LOCK_STUCK) after the others were removed; neither message holds the OS's own text.
    Returns the removed paths relative to .git, with /. An OSError listing .git propagates."""
    g = os.path.join(d, ".git")
    limit = LOCK_AGE * GIT_TIMEOUT
    now, old, young = time.time(), [], []
    for n in _lock_files(g):
        try:
            mtime = os.stat(os.path.join(g, *n.split("/"))).st_mtime
        except FileNotFoundError:   # its git just finished
            continue
        (old if now - mtime > limit else young).append(n)
    if young:
        raise RuntimeError(LOCK_YOUNG.format(", ".join(young), limit))
    removed, stuck = [], []
    for n in old:
        try:
            os.remove(os.path.join(g, *n.split("/")))
            removed.append(n)
        except FileNotFoundError:
            pass
        except OSError:
            stuck.append(n)
    if stuck:
        raise RuntimeError(LOCK_STUCK.format(", ".join(stuck)))
    return removed


def recover(d):
    """Undo what a killed run left: git lock files (LOCKS_REMOVED, first, since an abort needs index.lock), a rebase
    in progress (REBASE_UNDONE) or a merge in progress (MERGE_UNDONE); "" when nothing was left. Raises
    RuntimeError("recover failed: ...") when a rebase or merge is still there afterwards, and RuntimeError(LOCK_YOUNG
    or LOCK_STUCK) as _remove_locks. Call it only while holding lock(d): then no other backup runs git in the clone;
    a git that is not a backup still may, so only an old lock file counts as a leftover."""
    note, r = "", None
    removed = _remove_locks(d)
    if removed:
        note += LOCKS_REMOVED.format(", ".join(removed))
    if _rebasing(d):
        r = _abort_rebase(d)
        note += REBASE_UNDONE
    if _in_git(d, "MERGE_HEAD"):
        r = git(d, "merge", "--abort")
        note += MERGE_UNDONE
    if _rebasing(d) or _in_git(d, "MERGE_HEAD"):
        raise RuntimeError("recover failed: " + (_err(r) if r is not None else "git state left in .git"))
    return note


def current_branch(d):
    """The branch the clone is on (also an unborn one, in a fresh clone of an empty repo); None on a detached HEAD.
    Never assumes main or master."""
    r = git(d, "symbolic-ref", "-q", "--short", "HEAD")
    return (_out(r) or None) if r.returncode == 0 else None


def _unborn(d):
    return git(d, "rev-parse", "-q", "--verify", "HEAD").returncode != 0


def _remote_branch(d):
    """The data branch the remote already uses, for a clone with no commit yet: the branch the remote's HEAD names
    when it exists, else main when it exists, else the only branch, else DEFAULT_BRANCH when the remote has none
    (phone-view-* branches never count). Raises RuntimeError("fetch failed: ...") when the remote cannot be read
    and RuntimeError(SEVERAL_BRANCHES) when it cannot choose."""
    r = git(d, "ls-remote", "--symref", "origin")
    if r.returncode != 0:
        raise RuntimeError("fetch failed: " + _err(r))
    head, heads = None, []
    for line in _out(r).splitlines():
        left, _, name = line.partition("\t")
        name = name.strip()
        if left.startswith("ref: ") and name == "HEAD":
            head = left[len("ref: "):].strip()
        elif name.startswith("refs/heads/") and not name.startswith("refs/heads/phone-view-"):
            heads.append(name[len("refs/heads/"):])
    if head and head.startswith("refs/heads/") and head[len("refs/heads/"):] in heads:
        return head[len("refs/heads/"):]
    if not heads or DEFAULT_BRANCH in heads:
        return DEFAULT_BRANCH
    if len(heads) == 1:
        return heads[0]
    raise RuntimeError(SEVERAL_BRANCHES)


def data_branch(d):
    """The branch the backup goes to: the clone's own branch (current_branch) once it has a commit; None on a
    detached HEAD. A clone with no commit yet (a fresh clone of an empty repo) takes the remote's branch
    (_remote_branch), never the name its own git chose (init.defaultBranch differs between machines), and its unborn
    branch is renamed to it, so every machine backs up to one branch. Raises RuntimeError as _remote_branch, and
    RuntimeError("sync failed: ...") when the branch cannot be renamed."""
    b = current_branch(d)
    if b is None or not _unborn(d):
        return b
    want = _remote_branch(d)
    if want != b:
        r = git(d, "symbolic-ref", "HEAD", "refs/heads/" + want)
        if r.returncode != 0:
            raise RuntimeError("sync failed: " + _err(r))
    return want


def _fetch(d, branch):
    """Fetch only the data branch; the "+" moves the local tracking ref only, never a remote branch."""
    return git(d, "fetch", "-q", "origin", "+refs/heads/%s:refs/remotes/origin/%s" % (branch, branch))


def _rebase(d, branch):
    return git(d, "-c", "commit.gpgSign=false", "-c", "rebase.autoStash=true", "rebase", "--no-verify",
               "origin/" + branch)


def _undo_stopped_rebase(d, r, prefix):
    """After a rebase that exited non-zero: True when it had stopped (now undone), False when it never started.
    Raises RuntimeError(prefix + ...) when the rebase cannot be undone."""
    stopped = _rebasing(d)
    if stopped:
        r = _abort_rebase(d)
        if _rebasing(d):
            raise RuntimeError(prefix + _err(r))
    return stopped


def _reset_to(d, branch):
    r = git(d, "reset", "-q", "--hard", "origin/" + branch)
    if r.returncode != 0:
        raise RuntimeError("sync failed: " + _err(r))


def sync(d, branch):
    """Bring the clone up to the remote data branch before any file is written: (remote_has, note).

    remote_has is False when the remote has no such branch yet (an empty repo): the first push creates it. An unborn
    local branch is set to the remote branch; otherwise local commits are rebased onto it. Raises
    RuntimeError("fetch failed: ...") when the remote cannot be read, and RuntimeError("sync failed: ...") when git
    cannot move the clone.

    A rebase that stops here (another machine changed a file this clone's unpushed commit changed) is undone, the
    commit is kept under UNPUSHED_REF and the clone is reset to the remote branch: the note is SET_ASIDE, and the run
    writes its files again on top. The run whose own retry rebase stopped already reported failure (push raised
    CONFLICT); this only clears a commit an earlier run left, reported or killed. So no run leaves the clone
    mid-rebase and no commit can fail every day."""
    r = _fetch(d, branch)
    if r.returncode != 0:
        if git(d, "ls-remote", "--exit-code", "--heads", "origin", branch).returncode == 2:
            return False, ""
        raise RuntimeError("fetch failed: " + _err(r))
    if _unborn(d):
        _reset_to(d, branch)
        return True, ""
    r = _rebase(d, branch)
    if r.returncode == 0:
        return True, ""
    if not _undo_stopped_rebase(d, r, "sync failed: "):
        raise RuntimeError("sync failed: " + _err(r))
    r = git(d, "update-ref", UNPUSHED_REF, "HEAD")
    if r.returncode != 0:
        raise RuntimeError("sync failed: " + _err(r))
    _reset_to(d, branch)
    return True, SET_ASIDE


def commit(d, files, message):
    """Stage exactly the listed paths (relative to d) and commit them: the changed paths joined with ", ", or "" when
    nothing changed (no commit made). Raises RuntimeError("commit failed: ...") when git cannot stage or commit, for
    example over a leftover .git/index.lock, so a failure never reads as "nothing changed"."""
    files = list(files)
    if files:
        r = git(d, "add", "--", *files)
        if r.returncode != 0:
            raise RuntimeError("commit failed: " + _err(r))
    r = git(d, "diff", "--cached", "--quiet")
    if r.returncode == 0:
        return ""
    if r.returncode != 1:
        raise RuntimeError("commit failed: " + _err(r))
    r = git(d, "diff", "--cached", "--name-only", "-z")
    if r.returncode != 0:
        raise RuntimeError("commit failed: " + _err(r))
    names = [p for p in r.stdout.decode("utf-8", errors="replace").split("\0") if p]
    r = git(d, "-c", "commit.gpgSign=false", "commit", "--no-verify", "-q", "-m", message)
    if r.returncode != 0:
        raise RuntimeError("commit failed: " + _err(r))
    return ", ".join(names)


def _push(d, branch):
    return git(d, "push", "--no-verify", "-q", "origin", "HEAD:refs/heads/" + branch)


def push(d, branch):
    """Push HEAD to the remote data branch: "pushed", "pushed after rebasing onto another machine's backup", or ""
    when HEAD is unborn (nothing was ever committed). Never a force.

    A refused push is a race when the remote branch has moved past this clone: then the one branch is fetched, HEAD is
    rebased onto it once and pushed once more. Raises RuntimeError("push failed: ...") when the push failed for
    another reason (no rebase is tried), RuntimeError(CONFLICT) when the rebase stopped (it is undone first, so the
    clone is left on its own commit), and RuntimeError("push failed after rebase: ...") when the second push fails."""
    if _unborn(d):
        return ""
    first = _push(d, branch)
    if first.returncode == 0:
        return "pushed"
    if _fetch(d, branch).returncode != 0:
        raise RuntimeError("push failed: " + _err(first))
    # exit 1: origin/<branch> is not in HEAD's history, so another machine pushed first; 0 or an error: not a race
    if git(d, "merge-base", "--is-ancestor", "origin/" + branch, "HEAD").returncode != 1:
        raise RuntimeError("push failed: " + _err(first))
    r = _rebase(d, branch)
    if r.returncode != 0:
        if _undo_stopped_rebase(d, r, "push failed: "):
            raise RuntimeError(CONFLICT)
        raise RuntimeError("push failed: " + _err(r))
    r = _push(d, branch)
    if r.returncode == 0:
        return "pushed after rebasing onto another machine's backup"
    raise RuntimeError("push failed after rebase: " + _err(r))


_IMAGE_SUBJECT = "phone view "


def image_digest(d, mid):
    """The digest of the phone image on the remote branch image_branch(mid), as this clone last pushed it; "" when
    there is none or it is not the one this clone pushed (the branch was deleted, or the clone is new after a
    reinstall), so the caller makes and pushes the image again. Raises RuntimeError("image check failed: ...") when
    the remote cannot be read, also in a clone that never pushed an image: an offline machine skips the image."""
    ref = "refs/heads/" + image_branch(mid)
    r = git(d, "ls-remote", "origin", ref)
    if r.returncode != 0:
        raise RuntimeError("image check failed: " + _err(r))
    remote_sha = ""
    for line in _out(r).splitlines():
        sha, _, name = line.partition("\t")
        if name.strip() == ref:
            remote_sha = sha.strip()
    if not remote_sha:
        return ""
    r = git(d, "rev-parse", "-q", "--verify", IMAGE_REF + "^{commit}")
    if r.returncode != 0:
        return ""
    local_sha = _out(r)
    r = git(d, "log", "-1", "--format=%s", IMAGE_REF)
    subject = _out(r) if r.returncode == 0 else ""
    if not subject.startswith(_IMAGE_SUBJECT) or remote_sha != local_sha:
        return ""
    return subject[len(_IMAGE_SUBJECT):]


def delete_image(d, mid):
    """Delete this machine's image branch on the remote, whichever clone pushed it. None when there was none, "" when it
    is gone, else a short reason; never raises."""
    try:
        r = git(d, "ls-remote", "origin", "refs/heads/" + image_branch(mid))
        if r.returncode == 0 and not _out(r).strip():
            return None
        if r.returncode == 0:
            r = git(d, "push", "--no-verify", "-q", "origin", ":refs/heads/" + image_branch(mid))
    except (OSError, subprocess.SubprocessError) as e:
        return "image not deleted: %s" % e
    return "" if r.returncode == 0 else "image not deleted: " + _err(r)


def push_image(d, mid, png_path, digest):
    """Put the image at png_path on the remote branch image_branch(mid) as its only commit (no parent, one file
    IMAGE_FILE, subject "phone view <digest>") and force-push it: the image history never grows. "" on success, else
    a short reason; it never raises. Only this machine's own image branch is forced; the data branch's HEAD, index
    and work tree are never read or changed, and nothing is fetched. After a push that worked, IMAGE_REF points at
    the new commit, the tracking ref the push made is deleted and old unreachable objects are pruned (local space
    only). On failure IMAGE_REF still points at the last image pushed."""
    branch = image_branch(mid)
    try:
        r = git(d, "hash-object", "-w", "--no-filters", "--", png_path)   # bytes as they are, never line ends
        if r.returncode != 0:
            return "image not stored: " + _err(r)
        blob = _out(r)
        r = git(d, "mktree", "-z", input=b"100644 blob " + blob.encode("ascii") + b"\t" + IMAGE_FILE.encode("ascii")
                + b"\0")
        if r.returncode != 0:
            return "image not stored: " + _err(r)
        r = git(d, "commit-tree", "--no-gpg-sign", _out(r), "-m", _IMAGE_SUBJECT + digest)
        if r.returncode != 0:
            return "image not stored: " + _err(r)
        new = _out(r)
        r = git(d, "push", "--no-verify", "-q", "--force", "origin", new + ":refs/heads/" + branch)
        if r.returncode != 0:
            return "image push failed: " + _err(r)
        r = git(d, "update-ref", IMAGE_REF, new)
        if r.returncode != 0:
            return "image not stored: " + _err(r)
        git(d, "update-ref", "-d", "refs/remotes/origin/" + branch)   # failures here cost local space only
        git(d, "prune", "--expire=1.day.ago")
        return ""
    except (OSError, subprocess.SubprocessError) as e:
        return "image push failed: %s" % e
