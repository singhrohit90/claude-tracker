"""The whole suite, several test files at a time: python tests/run_parallel.py [-j N] [name ...]

Each file runs in its own Python process, as "python -m unittest discover -p <file>" would, so tests in one file never
see another file's state. A file that took over SPLIT seconds last time runs one process per test class. Prints each file's time, the output of a file that failed, and the totals. Exit code 1 when
a file fails. Longest files first (by the times of the last run, kept in the temp folder), so no long file starts last.
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
TIMES = os.path.join(tempfile.gettempdir(), "claude-tracker-test-times.json")
SPLIT = 300   # seconds
ALONE = {"test_tracker.py::PhoneView"}   # run by itself at the end: a real Edge screenshot with a time limit


def units(name, times):
    """What one process runs: the whole file, or one test class each for a file that took over SPLIT seconds (or has
    one of its classes timed already)."""
    if times.get(name, 0) <= SPLIT and not any(k.startswith(name + "::") for k in [*times, *ALONE]):
        return [name]

    def flat(suite):
        for t in suite:
            yield from flat(t) if isinstance(t, unittest.TestSuite) else [t]
    loader = unittest.TestLoader()
    found = list(flat(loader.discover(TESTS, pattern=name)))
    if loader.errors:   # it does not import: the whole file, whose output says why
        return [name]
    return sorted({f"{name}::{type(t).__name__}" for t in found})


def nicely():
    """A test process must not make the computer unusable: below normal priority, inherited by what it starts."""
    if os.name == "nt":
        return [sys.executable], {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS}
    nice = shutil.which("nice")
    return ([nice, "-n", "10", sys.executable] if nice else [sys.executable]), {}


def safe_env(folder):
    """The environment of every test process: TRACKER_HOME is a throwaway folder (tests/safe_home.py, which also
    notes a refused write to the real folder in the file named here)."""
    env = dict(os.environ, TRACKER_HOME=folder, TRACKER_TEST_HOME=folder,
               TRACKER_TEST_REFUSED=os.path.join(folder, "refused"),
               TRACKER_TEST_REAL=os.path.expanduser("~"))
    env.pop("CLAUDE_CONFIG_DIR", None)
    return env


def run(name, base):
    t = time.time()
    file, _, case = name.partition("::")
    what = ["discover", "-s", "tests", "-p", file] if not case else [f"{file[:-3]}.{case}"]
    env = dict(base, PYTHONPATH=os.pathsep.join([TESTS, ROOT])) if case else base
    command, options = nicely()
    r = subprocess.run([*command, "-m", "unittest", *what], cwd=ROOT, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
    out = r.stdout.decode("utf-8", "replace")
    ran = re.search(r"^Ran (\d+) tests? in ", out, re.M)
    skipped = re.search(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", out, re.M)
    # no "Ran" line: the file did not finish, whatever the exit code says
    ok = r.returncode == 0 and ran is not None
    return name, ok, int(ran.group(1)) if ran else 0, int(skipped.group(1)) if skipped else 0, time.time() - t, out


def last_times():
    try:
        with open(TIMES, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-j", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2)), help="files at a time")
    ap.add_argument("names", nargs="*", help="test files (default: all)")
    args = ap.parse_args(argv)
    every = sorted(n for n in os.listdir(TESTS) if n.startswith("test_") and n.endswith(".py"))
    names = [os.path.basename(n) for n in args.names] or every
    unknown = sorted(set(names) - set(every))
    if unknown:
        print("no such test file: " + ", ".join(unknown))
        return 2
    times = last_times()
    names = [u for n in names for u in units(n, times)]
    names.sort(key=lambda n: -times.get(n, float("inf")))   # one never timed goes first
    start, results = time.time(), []
    folder = tempfile.mkdtemp(prefix="tracker-test-home-")
    env = safe_env(folder)
    for jobs, batch in ((max(1, args.j), [n for n in names if n not in ALONE]), (1, [n for n in names if n in ALONE])):
        with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
            for done in concurrent.futures.as_completed([pool.submit(run, n, env) for n in batch]):
                name, ok, ran, skipped, took, out = done.result()
                results.append(done.result())
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {ran} tests, {took:.0f} s", flush=True)
                if not ok:
                    print(out, flush=True)
    try:
        with open(env["TRACKER_TEST_REFUSED"], encoding="utf-8") as f:
            reached = sorted(set(f.read().split()))
    except OSError:
        reached = []
    shutil.rmtree(folder, ignore_errors=True)
    try:
        times.update({r[0]: round(r[4], 1) for r in results})
        with open(TIMES, "w", encoding="utf-8") as f:
            json.dump(times, f)
    except OSError:
        pass
    failed = sorted(r[0] for r in results if not r[1])
    files = len({r[0].partition("::")[0] for r in results})
    print(f"Ran {sum(r[2] for r in results)} tests from {files} files in {time.time() - start:.0f} s, "
          f"{args.j} at a time; skipped {sum(r[3] for r in results)}")
    if reached:
        print("FAILED: a test tried to write to the real Claude folder (refused): " + ", ".join(reached))
    print("FAILED: " + ", ".join(failed) if failed else "" if reached else "OK")
    return 1 if failed or reached else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")   # a failed file's output may hold characters the console lacks
    sys.exit(main(sys.argv[1:]))
