"""The part of an update that must run on the code from before it (tracker_update.py).

The page server copies this one file into a temp folder outside the clone BEFORE the update touches the clone, and starts
it there. It then waits for the updated page server and, when that does not answer, puts the version from before back and
starts it. So it uses the standard library only and never imports anything from the clone: everything it needs is
imported here, at its start. tracker_update imports it too, so the steps exist once.

Run: python -I tracker_update_helper.py <spec.json>
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

if os.name == "nt":
    import ctypes   # now: nothing is imported once the update runs

GIT_TIMEOUT = 120       # seconds per git call
STEP_TIMEOUT = 300      # seconds for install and wsl-setup
KILL_WAIT = 10          # seconds to end a step that took too long, and again to collect what it wrote
LOOK = 0.5              # seconds between two looks of the helper
GONE_LOOKS = 10   # looks in a row without the state file
GIVE_UP = 1800          # seconds the helper waits for the old server to end
READY_FILE = "ready"    # in the helper's folder: it has imported everything and read its orders
PID_FILE = "new.pid"    # in the helper's folder: the process the old server started after itself
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_REPLACE_TRIES = 20


def no_window():
    return {"creationflags": _NO_WINDOW} if os.name == "nt" else {}


def git_env():
    """Without every GIT_* variable, which could point git away from the clone or change what it does; never a prompt."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_EDITOR="true")
    return env


def end_tree(proc):
    """End proc and what it started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=KILL_WAIT, **no_window())
        else:
            os.killpg(proc.pid, signal.SIGKILL)   # run() gave it a group of its own
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run(argv, timeout, binary=False, **kw):
    """subprocess.run with its output read, stdin closed, no window, and a time limit that holds: subprocess.run waits
    without limit for a grandchild that keeps the output open. returncode -1 and the reason in stderr when it did not
    run or did not end in time."""
    if not binary:
        kw.update(encoding="utf-8", errors="replace")
    kw.update(no_window() if os.name == "nt" else {"start_new_session": True})
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(argv, -1, "", type(e).__name__)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        end_tree(proc)
        try:
            proc.communicate(timeout=KILL_WAIT)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return subprocess.CompletedProcess(argv, -1, "", "TimeoutExpired")
    except BaseException:   # Ctrl+C: nothing is left running
        end_tree(proc)
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def git(clone, *args, timeout=GIT_TIMEOUT, binary=False):
    """`git -C clone <args>`: a list, no shell, no prompt, no window, stdin closed, a time limit. The CompletedProcess,
    its output as text (binary: bytes); a git that cannot run or takes too long gives returncode -1 and the reason in
    stderr."""
    r = run(["git", "-C", clone, "-c", "gc.autoDetach=false", *args], timeout, binary=binary, env=git_env())
    if r.returncode == -1:
        r.stderr = f"git did not run: {r.stderr}"
    return r


def head(clone):
    r = git(clone, "rev-parse", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def last_line(text):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return lines[-1][:200] if lines else ""


def read_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    return d if isinstance(d, dict) else {}


def write_state(path, data):
    """Through a temp file and os.replace, tried again while a reader holds the old file open (Windows)."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f)
    for left in range(_REPLACE_TRIES - 1, -1, -1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if not left:
                os.remove(tmp)
                raise
            time.sleep(0.05)


def step_env():
    """The environment of install, wsl-setup and selftest: as a plain terminal's. The two session variables would make
    selftest of a server started from Claude Code differ from one started at log-on."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", NO_COLOR="1")
    for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        env.pop(name, None)
    return env


def tracker(clone, python, args, timeout=STEP_TIMEOUT):
    """`python <clone>/tracker.py <args>` in a process of its own: (exit code, stdout, stderr); code -1 when it did not
    run or took too long."""
    r = run([python, os.path.join(clone, "tracker.py"), *args], timeout, cwd=clone, env=step_env())
    if r.returncode == -1:
        return -1, "", r.stderr
    return r.returncode, r.stdout or "", r.stderr or ""


def problem_line(out, err):
    """The line of install's output that names what is wrong (tracker.cmd_install): not simply its last one, which is
    most often about something that went well."""
    if "Traceback" not in err:
        lines = [x.strip() for x in out.splitlines() if x.strip()]
        marks = ("does not exist; skipped", "nothing changed", "Cannot read ", "tracker-machine.json: ",
                 "tracker-config.json: ", "with a space")
        for n, x in enumerate(lines):
            if x.startswith("Nothing installed or changed") and n:
                return lines[n - 1][:300]
            if any(m in x for m in marks):
                return x[:300]
    return last_line(err) or last_line(out)


def set_up(clone, python, install, wsl, before=0, say_before=True):
    """install, and wsl-setup when WSL is set up here, with the code now in the clone. (problem, note): a problem means
    the install failed; a note something that does not make an update fail. before: the exit code install already had
    with the code from before the update (0: none), which the same code does not make a failure; say_before: whether
    the note names it."""
    notes = []
    if install:
        code, out, err = tracker(clone, python, ["install"])
        if code:
            why = problem_line(out, err) or "exit code %s" % code
            if code != before or code < 0 or "Traceback" in err:
                return f"install failed: {why}", ""
            if say_before:
                notes.append(f"install reports the same problem as before the update: {why}")
    if wsl:
        code, out, err = tracker(clone, python, ["wsl-setup", *wsl])
        if code:
            notes.insert(0, f"WSL was not updated. Run: python tracker.py wsl-setup {wsl[0]} {wsl[1]}")
    return "", "; ".join(notes)


def not_old(clone, old, new):
    """The files of the step from old to new that are not as in old: [(path, old's blob, whether it is as in new)],
    a blob being "" for no file. None when git cannot say. Read as git reads them: line ends converted."""
    r = git(clone, "diff", "--raw", "--no-abbrev", "--no-renames", "-z", old, new, "--")
    if r.returncode:
        return None
    parts = r.stdout.split("\0")
    blobs = {}   # path -> (old's, new's)
    for info, path in zip(parts[::2], parts[1::2]):
        _, _, was, now, _ = info.split()
        blobs[path] = tuple("" if not x.strip("0") else x for x in (was, now))
    disk = {p: "?" if os.path.lexists(os.path.join(clone, p)) else "" for p in blobs}
    files = [p for p in blobs if os.path.isfile(os.path.join(clone, p))]
    for n in range(0, len(files), 100):
        r = git(clone, "hash-object", "--", *files[n:n + 100])
        if r.returncode:
            return None
        disk.update(zip(files[n:n + 100], r.stdout.split()))
    return [(p, was, disk[p] == now) for p, (was, now) in blobs.items() if disk[p] != was]


def _restore(clone, old, path, was):
    """Write path as it was in old (was: its blob; "" when old has none), without git's index. True when done."""
    file = os.path.join(clone, path)
    try:
        if not was:
            os.remove(file)
            return True
        r = git(clone, "cat-file", "--filters", f"{old}:{path}", binary=True)
        if r.returncode:
            return False
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "wb") as f:
            f.write(r.stdout)
        return True
    except FileNotFoundError:
        return not was
    except OSError:
        return False


def put_back(clone, old, new):
    """With HEAD still old: git writes files before it moves HEAD, so a merge that failed or was killed can leave new
    ones. A file that is exactly new's is put back to old's; anything else is not touched. Returns "" or what is left."""
    found = not_old(clone, old, new)
    if found is None:
        return "git cannot tell whether the files are those from before: run git status in the tracker's folder"
    locked = os.path.exists(os.path.join(clone, ".git", "index.lock"))
    left, restored = [], []
    for path, was, is_new in found:
        if is_new and _restore(clone, old, path, was):
            restored.append(path)
        else:
            left.append((path, was))
    if restored or any(was for _, was in left):   # else: only files old has none of, where git refused to write
        mixed = [path for path, _ in left]
    else:
        mixed = []
    r = git(clone, "diff", "--cached", "--name-only", "--no-renames", "-z", old, "--")
    staged = [p for p in r.stdout.split("\0") if p and p not in mixed] if r.returncode == 0 else []
    if staged and not locked:
        git(clone, "reset", "-q", old, "--", *staged)
    says = []
    if mixed:
        says.append(f"the files are mixed: {', '.join(mixed[:3])}{' and more' if len(mixed) > 3 else ''}: neither the "
                    "old nor the new version, left as found (git status lists them)")
    if locked:
        says.append("git left .git/index.lock: delete it when no git runs in the tracker's folder")
    return "; ".join(says)


def files_are_old(clone, old, new):
    """Whether HEAD is old and every file of the step to new is as in old."""
    if head(clone) != old:
        return False
    found = not_old(clone, old, new)
    return found is not None and not any(was for _, was, _ in found) and not any(x for _, _, x in found)


def go_back(clone, old, new, python, install, wsl, before=0):
    """Put commit old back where new was merged, or partly. git reset --keep refuses rather than overwrites a changed
    file. Returns "" or what is left to do."""
    now = head(clone)
    if now == old:
        left = put_back(clone, old, new)
        if left:
            return left
    elif now != new:
        return "the clone is on another commit than expected, so nothing was put back"
    else:
        r = git(clone, "reset", "--keep", old)
        if r.returncode:
            return (f"the files could not be put back ({last_line(r.stderr)}). In the tracker's folder run: "
                    f"git reset --keep {old[:12]}")
    problem, note = set_up(clone, python, install, wsl, before, say_before=False)
    return problem or note


def alive(pid):
    """Whether process pid still runs."""
    if not pid:
        return False
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        h = kernel.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if not h:
            return False
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(h), 0) == 0x102   # WAIT_TIMEOUT
        finally:
            kernel.CloseHandle(ctypes.c_void_p(h))
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"   # ended, and nobody has asked for it yet
    except (OSError, IndexError):
        pass
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def stop(pid):
    """End the server the old one started, which does not answer, and what it started."""
    if not alive(pid):
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, **no_window())
        else:
            os.kill(int(pid), signal.SIGKILL)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def ping(port):
    """The run of the page server on port, or ""."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/ping", timeout=2) as r:
            d = json.loads(r.read(4096))
        return d["run"] if d.get("app") == "claude-tracker" else ""
    except Exception:
        return ""


def log(file, text):
    try:
        with open(file, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " update helper: " + text + "\n")
    except OSError:
        pass


def start_server(spec):
    """The page server from the clone, as Restart server starts it; its stderr goes to restart.log."""
    script = os.path.join(spec["clone"], "tracker.py")
    with open(spec["restart_log"], "w", encoding="utf-8") as err:
        subprocess.Popen([spec["server_python"], script, "serve", "--no-browser"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=err, close_fds=True, cwd=spec["clone"], **no_window())


def watch(spec, folder, clock=time.monotonic):
    """Wait for the old server to end and the new one to answer; else put the old version back and start it. Returns
    what happened."""
    state_file, end, deadline, s, gone = spec["state"], clock() + GIVE_UP, None, {}, 0
    while True:
        running = deadline is None and alive(spec["old_pid"])   # asked first: then the state has its last words
        fresh = read_state(state_file)
        if not fresh and not os.path.exists(state_file):
            gone += 1   # leaving is the unsafe side: nobody else would put the old version back
            if gone >= GONE_LOOKS:
                return "the state is gone"
            time.sleep(LOOK)
            continue
        gone = 0
        s = fresh or s   # a read can meet a write (Windows): the last one read counts
        if s and (s.get("to") != spec["to"] or s.get("step") == "failed"):
            return "ended by the server"
        run = ping(spec["port"])   # also while the old process is still ending
        if run and run != spec["old_run"]:
            return "the new version answers"
        if deadline is not None:
            if clock() > deadline:
                break
        elif running:
            if clock() > end:
                return "gave up: the old server did not end"
        elif s.get("step") in ("restart", "done"):
            deadline = clock() + spec["wait"]   # counted from the old server's end
        elif fresh or clock() > end:
            return "the server ended during the update: left as it is"   # its next start says which step
        time.sleep(LOOK)
    log(spec["log"], f"the new version did not answer within {spec['wait']} s: going back")
    try:
        with open(os.path.join(folder, PID_FILE), encoding="ascii") as f:
            stop(int(f.read()))
    except (OSError, ValueError):
        pass
    def note(**more):   # a state that cannot be written must not keep the old server from starting
        try:
            write_state(state_file, dict(s, **more))
        except OSError as e:
            log(spec["log"], f"cannot write the state: {type(e).__name__}")
    note(step="back", helper=os.getpid())
    left = go_back(spec["clone"], spec["from"], spec["to"], spec["python"], spec["install"], spec["wsl"],
                   spec.get("install_before", 0))
    reason = f"the new version did not start within {spec['wait']} s"
    if left:
        reason += f"; {left}"
    elif spec["from"] == spec["to"]:   # finishing, with no earlier commit known
        reason += "; the files are those of the new version"
    else:
        reason += "; the version from before was put back"
    note(step="failed", reason=reason, told=False)
    log(spec["log"], reason)
    start_server(spec)
    return "went back"


def main(argv):
    with open(argv[0], encoding="utf-8") as f:
        spec = json.load(f)
    folder = os.path.dirname(os.path.abspath(argv[0]))
    os.chdir(folder)
    with open(os.path.join(folder, READY_FILE), "w") as f:
        f.write("ready")
    try:
        log(spec["log"], watch(spec, folder))
    except Exception as e:
        log(spec["log"], f"stopped: {type(e).__name__}")
        return 1
    finally:
        os.chdir(os.path.dirname(folder))
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
