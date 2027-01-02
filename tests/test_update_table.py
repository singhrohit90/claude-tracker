"""Every way an update can end, against what is really there.

Every exit (an error, Ctrl+C or a killed process at each step, also during the way back) x (the way back works or is
refused) x (an update, or finishing one) x (the owner edits one of the files at that moment, or not). The clone and git are made up in memory, so it is fast: real git's part is in
test_update. For each cell the text, "left" in the state, the offer to finish and what a new look gives must agree with
the files that are there, and the owner's own file stays."""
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
import safe_home  # noqa: E402,F401
import tracker_update as u  # noqa: E402
import tracker_update_helper as h  # noqa: E402

OLD, NEW, NEWER = "a" * 40, "b" * 40, "c" * 40
FILES = {"a.txt": ("a0", "a1"), "b.txt": ("", "b1")}   # path: (old's content, new's); "" is no file
EXITS = ("checking", "install before", "selftest before", "helper start", "merge", "merge done", "install",
         "wsl-setup", "selftest", "last write", "state unwritable", "back: reset", "back: install", "back: wsl-setup")
KINDS = ("error", "ctrl-c", "kill")


class Killed(BaseException):
    pass


class _Stack(list):
    """Context managers entered one by one, left in reverse."""

    def enter_context(self, cm):
        cm.__enter__()
        self.append(cm)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for cm in reversed(self):
            cm.__exit__(None, None, None)


class World:
    def __init__(self, exit_, kind, refused, finish, owner):
        self.exit, self.kind, self.refused, self.finish, self.owner = exit_, kind, refused, finish, owner
        self.head = NEW if finish else OLD
        self.files = {p: v[1 if finish else 0] for p, v in FILES.items()}
        self.installed = "new" if finish else "old"   # whose install the computer has
        self.going_back = self.dead = self.fired = self.selftested = self.fail_now = False
        self.unwritable = False   # set when the cell's update starts

    def hit(self, name):
        """The exit this cell is about: True for an error to be answered as a failure; else raises."""
        if name != self.exit or self.fired or self.dead:
            return False
        self.fired = True
        if self.owner:
            self.files["a.txt"] = "mine"
        if self.kind == "error":
            return True
        if self.kind == "ctrl-c":
            raise KeyboardInterrupt
        self.dead = True   # from here on nothing is changed any more
        raise Killed

    def version(self):
        return "new" if self.head == NEW else "old"

    def truth(self):
        for name, at, n in (("new", NEW, 1), ("old", OLD, 0)):
            if self.head == at and all(self.files[p] == v[n] for p, v in FILES.items()):
                return name
        return "mixed"

    # ---- what stands in for git and tracker.py
    def git(self, clone, *args, **kw):
        def done(code=0, out=""):
            return subprocess.CompletedProcess(args, code, out, "" if not code else "error: made up")
        if args[0] == "merge" and "--ff-only" in args:
            if self.dead:
                return done(-1)
            if self.finish:
                return done(-1) if self.hit("merge") or self.hit("merge done") else done()
            if "mine" in self.files.values():   # git refuses to write over a changed file, before it writes anything
                return done(1)
            self.files["a.txt"] = FILES["a.txt"][1]
            if self.hit("merge"):
                return done(-1)
            self.files, self.head = {p: v[1] for p, v in FILES.items()}, NEW
            return done(-1) if self.hit("merge done") else done()
        if args[0] == "reset" and "--keep" in args:
            self.going_back = True
            # git reset --keep refuses to write over a changed file
            if self.dead or self.refused or self.hit("back: reset") or "mine" in self.files.values():
                return done(1)
            self.head, self.files = args[-1], {p: v[0 if args[-1] == OLD else 1] for p, v in FILES.items()}
            return done()
        if args[0] == "merge-base":
            return done(0 if args[-2] != NEWER else 1)
        if args[0] == "config":
            return done(0, "https://github.com/some-owner/some-repo.git\n")
        return done()

    def tracker(self, clone, python, args, timeout=0):
        if self.dead:
            return -1, "", "dead"
        if args[0] == "install" and not self.finish and not self.going_back and self.head == OLD:   # the baseline
            if self.hit("install before"):
                return 3, "", ""
            return 0, "", ""
        name = args[0] if args[0] == "wsl-setup" else "install"
        if self.hit(("back: " if self.going_back else "") + name):
            return 1, "made up failure", ""
        if name == "install":
            self.installed = self.version()
        return 0, "", ""

    def selftest(self, clone, python):
        if not self.selftested and not self.finish:
            self.selftested = True
            if self.hit("selftest before"):
                raise OSError("made up")
            return set(), False
        self.selftested = True
        if self.fail_now or self.hit("selftest"):
            return {"FAIL made up"}, False
        if self.exit.startswith("back:"):   # something must start the way back
            return {"FAIL made up"}, False
        return set(), False


class Table(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tracker-update-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.clone, self.home = os.path.join(self.root, "clone"), os.path.join(self.root, "home")
        os.makedirs(os.path.join(self.clone, ".git"))
        os.makedirs(self.home)

    @contextlib.contextmanager
    def world(self, w):
        real_write = u.write_state

        def write(data):
            if w.dead:
                return
            if data.get("step") in ("done", "restart") and w.hit("last write"):
                raise PermissionError("made up")
            if w.unwritable and data.get("step") in ("done", "restart", "failed"):   # how it ended is not taken
                w.fired = True
                if w.owner:
                    w.files["a.txt"] = "mine"
                raise PermissionError("made up")
            real_write(data)

        def may_update(clone, commit, tag):
            if not w.selftested and not w.fired and w.exit == "checking" and w.hit("checking"):
                return "made up refusal"
            return ""

        def changed(clone, old, new):   # (path, old's, new's, on disk)
            if old == new:
                return []
            return [(p, v[0], v[1], w.files[p]) for p, v in FILES.items()]

        def restore(clone, old, path, was):
            if w.dead or w.refused or w.hit("back: reset"):
                return False
            w.going_back = True
            w.files[path] = was
            return True

        def start_helper(spec):
            if w.hit("helper start"):
                raise u.Refused("made up: no helper")
            return self.root
        patches = [(u, "write_state", write), (u, "may_update", may_update), (u, "selftest", w.selftest),
                   (u, "fetch_release", lambda clone, tag: NEWER if tag == "v1.2.0" else NEW),
                   (u, "link_at", lambda clone, commit: 1), (u, "link_here", lambda clone: 1),
                   (u, "_commit", lambda clone, name: name if name in (OLD, NEW) else ""),
                   (u, "preimport", lambda: None), (u, "start_helper", start_helper),
                   (u.Updater, "wsl_pair", staticmethod(lambda: ["Distro", "someone"])),
                   (h, "git", w.git), (h, "head", lambda clone: w.head), (h, "tracker", w.tracker),
                   (h, "changed", changed), (h, "_restore", restore)]
        env = {"TRACKER_HOME": self.home, "TRACKER_BACKUP": os.path.join(self.root, "backup")}
        with _Stack() as stack:
            stack.enter_context(unittest.mock.patch.dict(os.environ, env))
            for obj, name, value in patches:
                stack.enter_context(unittest.mock.patch.object(obj, name, value))
            yield

    def cell(self, w):
        """What is wrong in this cell: a list, empty when all agrees; None when the exit is not reached."""
        offer = {"tag": "v1.1.0", "commit": NEW, "url": "u", "breaks": False, "cannot": "", "finish": w.finish}
        with self.world(w):
            with contextlib.suppress(OSError):
                os.remove(u.state_path())
            if w.finish:
                u.write_state({"step": "failed", "tag": "v1.1.0", "url": "u", "from": OLD, "to": NEW, "told": False,
                               "left": "new", "merged": True, "fails_before": [], "broken_before": False})
            up = u.Updater(self.clone, "v1.0.0", get=lambda *a: None, install=True)
            up.offer = offer
            w.unwritable = w.exit == "state unwritable" and w.kind == "error"
            server = {"run": "r", "pid": 1, "port": 1, "python": sys.executable} if w.exit == "helper start" else None
            try:
                up.run(offer, server)
            except (KeyboardInterrupt, Killed):
                pass
            if not w.fired:
                return None
            bad = []
            if w.dead:
                w.dead = False
                u.at_start(self.clone)
            elif w.unwritable:   # the page still says it; then a server starts that can write
                said = (up.view()["failed"] or {}).get("reason", "")
                if not said:
                    bad.append("the failure is not said")
                w.unwritable = False
                u.at_start(self.clone)
            bad += self.wrong(w, up)
            if w.exit == "merge done" and w.kind == "kill" and u.unfinished(self.clone, 1):
                bad += self.finish_that_fails(w)
            return bad

    def finish_that_fails(self, w):
        """Killed right after the merge; finishing then fails: back to where that update started."""
        w.fail_now, w.going_back = True, False
        up = u.Updater(self.clone, "v1.0.0", get=lambda *a: None, install=True)
        up.offer = u.unfinished(self.clone, 1)
        up.run(up.offer)
        expected = ("mixed" if w.owner else "new") if w.refused or w.owner else "old"
        return [] if w.truth() == expected else [f"after a failed finish the files are {w.truth()}, not {expected}"]

    def wrong(self, w, up):
        bad = []
        s, truth = u.read_state(), w.truth()
        step, reason = s.get("step"), str(s.get("reason") or "")
        if step in ("done", "restart"):
            if truth != "new" and not (w.owner and w.head == NEW):
                bad.append(f"says done, the files are {truth}")
        elif step != "failed":
            bad.append(f"state is left as {step!r}")
        else:
            said = {"old": "version from before is in place" in reason.lower(), "new": "are those of v1.1.0" in reason,
                    "mixed": "mixed" in reason}
            if [k for k, v in said.items() if v] != [truth]:
                bad.append(f"text says {[k for k, v in said.items() if v]}, the files are {truth}: {reason}")
            if "nothing was changed" in reason:
                bad.append("says nothing was changed")
            if s.get("left") != truth:
                bad.append(f"left is {s.get('left')!r}, the files are {truth}")
            if truth == "old" and w.installed == "new" and "tracker.py install" not in reason:
                bad.append("does not say that install may be the new version's")
        # the new files stayed: they are all there, or HEAD is on them and the owner has changed one since
        finishable = step == "failed" and (truth == "new" or w.owner and w.head == NEW)
        half = u.unfinished(self.clone, 1)
        if bool(half) != finishable:
            bad.append(f"finish offered: {bool(half)}, expected {finishable}")
        kept = bool(up.offer and up.offer.get("finish"))
        if not w.dead and w.kind == "error" and w.exit != "state unwritable" and step == "failed" and kept != finishable:
            bad.append(f"the page's offer is finish: {kept}, expected {finishable}")
        looked = u.look(self.clone, "v1.0.0", 1, get=lambda *a: None)
        if bool(looked and looked.get("finish")) != finishable:
            bad.append(f"a new look offers finish: {bool(looked and looked.get('finish'))}, expected {finishable}")
        def offered():
            o = u.look(self.clone, "v1.0.0", 1, get=lambda *a: {"tag_name": "v1.2.0"})
            return o and o["tag"]
        if offered() != ("v1.1.0" if finishable else "v1.2.0"):
            bad.append(f"with a newer release out, {offered()} is offered")
        if finishable:
            u.write_state(dict(u.read_state(), later="v1.1.0"))
            if offered() != "v1.2.0":
                bad.append(f"finishing put away: a newer release is not offered: {offered()}")
        if w.owner and w.files["a.txt"] != "mine":
            bad.append(f"the owner's edit is gone: {w.files['a.txt']!r}")
        return bad

    def test_every_exit(self):
        cells, failed, unreached = 0, {}, []
        for owner in (False, True):
            for finish in (False, True):
                for refused in (False, True):
                    for exit_ in EXITS:
                        for kind in KINDS:
                            name = (f"{'finish' if finish else 'update'} | {exit_} | {kind} | back "
                                    f"{'refused' if refused else 'works'}{' | owner edits' if owner else ''}")
                            try:
                                bad = self.cell(World(exit_, kind, refused, finish, owner))
                            except BaseException as e:   # a cell that blows up is a failure of that cell
                                bad = [f"blew up: {type(e).__name__}: {e}"]
                            if bad is None:
                                unreached.append(name)
                                continue
                            cells += 1
                            if bad:
                                failed[name] = bad
        for name in unreached:
            print(f"UNREACHED {name}", file=sys.stderr)
        print(f"\n{cells} cells, {len(failed)} wrong", file=sys.stderr)
        for name, bad in failed.items():
            print(f"WRONG {name}: {'; '.join(bad)}", file=sys.stderr)
        self.assertEqual((cells, len(unreached)), (260, 76), "the exits reached changed")
        self.assertEqual(len(failed), 0, f"{len(failed)} of {cells} cells are wrong (listed above)")


if __name__ == "__main__":
    unittest.main()
