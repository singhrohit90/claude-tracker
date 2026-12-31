"""Tests for plan 04.1-02 (SETUP-02, SETUP-03, SETUP-07): the sender's hub files behind the page's Join hub and
Leave hub, the pending join, the firewall line and hub-serve's first line.
Run: python -m unittest discover -s tests -p "test_setup_tracker.py"

Every test works in its own temp TRACKER_HOME, with HOME and USERPROFILE beside it and CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed, and asserts that the files it touches lie in there before it acts: nothing here reads or
writes the real ~/.claude. The host name is patched to office-laptop, no connection is opened, no server is started
and no PowerShell runs (subprocess.run is patched in every test). Tokens are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_hub as th  # noqa: E402
import tracker_web  # noqa: E402

HOST = "office-laptop"
PORT = 47999
A = "http://office-laptop:47999"
B = "http://home-desktop:47999"
MID = "a" * 32
TA = "tok-alpha-0001"
TB = "tok-beta-0002"
TJ = "join-" + "q" * 34 + "0009"   # 43 characters, masked as ****0009
C1, C2, C3 = 1800000001, 1800000002, 1800000003


def ADD_LINE(u, last4):
    return f"Added {u} (token ****{last4}). Restart the page server (Settings > Server > Restart server) so it starts sending."


def BAD_ADDRESS(t):
    return f"Not a hub address: {t}. Use http://<host>:<port> or https://<host>, without a user name, a query or #."


def write_json(file, obj):
    with open(file, "w", encoding="utf-8", newline="") as f:
        json.dump(obj, f, indent=1)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test, the host name and the port patched, and every
    subprocess.run refused unless a test stubs it itself."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        os.makedirs(self.home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.root,
                                                    "USERPROFILE": self.root})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        for p in (tracker.default_home(), th.hub_path(), th.store_path(), tracker.path("tracker.log"),
                  tracker.machine_path(), tracker.shared_path("tracker-config.json")):
            self.assert_inside(p)
        for target, kw in (("socket.gethostname", {"return_value": HOST}), ("platform.node", {"return_value": HOST})):
            m = unittest.mock.patch(target, **kw)
            m.start()
            self.addCleanup(m.stop)
        port = unittest.mock.patch.object(tracker_web, "PORT", PORT)
        port.start()
        self.addCleanup(port.stop)
        run = unittest.mock.patch.object(tracker.subprocess, "run",
                                         side_effect=AssertionError("subprocess.run in a test that did not stub it"))
        run.start()
        self.addCleanup(run.stop)
        self.mfile = tracker.machine_path()
        self.cfile = tracker.shared_path("tracker-config.json")

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def call(self, *argv):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(argv))
        return code, out.getvalue()

    def machine(self, **extra):
        write_json(self.mfile, dict({"id": MID, "label": "office laptop", "timezone": "UTC"}, **extra))

    def config(self, obj):
        write_json(self.cfile, obj)

    def read(self, file):
        with open(file, encoding="utf-8") as f:
            return json.load(f)

    def files(self):
        return sorted(os.listdir(self.home))

    def state(self):
        """Every file in home with its bytes: equal before and after means nothing was written or created."""
        return {n: read_bytes(os.path.join(self.home, n)) for n in self.files()}

    def log_text(self):
        p = tracker.path("tracker.log")
        return read_bytes(p).decode("utf-8", "replace") if os.path.exists(p) else ""

    def need(self, name):
        got = getattr(tracker, name, None)
        if got is None:
            self.fail(f"tracker.{name} is missing")
        return got


class Tracer(Home):
    def test_page_join_then_cli_add_or_remove_clears_it(self):
        pending = {A: {"created": C1, "expired": False}}
        self.machine(hub_tokens={A: TJ}, hub_pending=pending)
        self.config({"hubs": [{"url": A}]})
        code, _ = self.call("hub", "--add", A, "--token", TB)
        self.assertEqual(code, 0)
        self.assertNotIn("hub_pending", self.read(self.mfile))
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {A: TB})
        removed = [f"Removed {A} from {self.mfile}.", f"Removed the token for {A} from {self.mfile}."]
        self.machine(hub_tokens={A: TJ}, hub_pending=pending)
        self.config({"hubs": [{"url": A}]})
        code, out = self.call("hub", "--remove", A)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), removed)
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {})
        self.assertNotIn("hub_pending", self.read(self.mfile))
        # a join made from the page
        self.machine()
        self.config({})
        u = self.need("hub_address")(HOST, PORT)
        self.assertEqual(u, A)
        self.assertEqual(self.need("hub_store")(u, TJ, pending=C1), ("added", ""))
        self.assertEqual(self.read(self.mfile), {"id": MID, "label": "office laptop", "timezone": "UTC",
                                                 "hub_tokens": {A: TJ}, "hub_pending": pending,
                                                 "hubs": [{"url": A}]})
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(read_bytes(self.mfile).decode("utf-8").count(TJ), 1)
        self.assertNotIn(TJ, read_bytes(self.cfile).decode("utf-8"))
        code, out = self.call("hub")
        self.assertEqual(code, 0)
        self.assertIn(f"{A}  token ****0009", out.splitlines())
        self.assertNotIn(TJ, out)
        code, out = self.call("hub", "--remove", A)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), removed)
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {})
        self.assertNotIn("hub_pending", self.read(self.mfile))
        self.assertNotIn(TJ, self.log_text())

    def test_cli_add_then_page_leave(self):
        self.machine()
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        unstore, store = self.need("hub_unstore"), self.need("hub_store")
        self.assertEqual(unstore(A), (True, ""))
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {})
        before = self.state()
        self.assertEqual(unstore(A), (False, ""))
        self.assertEqual(self.state(), before)
        self.assertEqual(store(A, TA), ("added", ""))
        self.assertIn(f"{A}  token ****0001", self.call("hub")[1].splitlines())
        before = self.state()
        self.assertEqual(store(A, TA), ("already", ""))
        self.assertEqual(self.state(), before)
        self.assertNotIn("hub_pending", self.read(self.mfile))
        # direction A: a token without pending replaces a waiting page join
        self.assertEqual(unstore(A), (True, ""))
        self.assertEqual(store(A, TJ, pending=C1), ("added", ""))
        outcome, problem = store(A, TA)
        self.assertEqual(problem, "")
        self.assertIn(outcome, ("added", "already"))
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {A: TA})
        self.assertNotIn("hub_pending", self.read(self.mfile))
        self.assertEqual(unstore(A), (True, ""))
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {})

    def test_cli_lines_unchanged(self):
        self.machine()
        self.config({})

        def run(*argv):
            code, out = self.call(*argv)
            return code, out.splitlines()
        self.assertEqual(run("hub", "--add", A, "--token", TA), (0, [ADD_LINE(A, "0001")]))
        self.assertEqual(run("hub", "--add", A, "--token", TA), (0, [f"Already configured: {A}"]))
        self.assertEqual(run("hub", "--remove", A), (0, [f"Removed {A} from {self.mfile}.",
                                                        f"Removed the token for {A} from {self.mfile}."]))
        self.assertEqual(run("hub", "--remove", A), (0, [f"Not configured: {A}"]))
        os.remove(self.mfile)
        self.assertEqual(run("hub", "--add", "office-laptop:47999", "--token", TA),
                         (2, [BAD_ADDRESS("office-laptop:47999")]))
        self.assertFalse(os.path.exists(self.mfile))


class HubAddress(Home):
    def test_bare_names_get_the_port(self):
        f = self.need("hub_address")
        for text, port, want in (("office-laptop", 47999, A), ("Office-Laptop", 47999, A),
                                 ("  office-laptop\r\n", 47999, A), ("office-laptop", 48001, "http://office-laptop:48001"),
                                 ("office-laptop:48000", 47999, "http://office-laptop:48000"),
                                 ("office-laptop.home.test", 47999, "http://office-laptop.home.test:47999"),
                                 ("192.0.2.7", 47999, "http://192.0.2.7:47999"),
                                 ("[2001:db8::1]:48000", 47999, "http://[2001:db8::1]:48000")):
            self.assertEqual(f(text, port), want, repr(text))

    def test_full_addresses_as_given(self):
        f = self.need("hub_address")
        self.assertEqual(f("http://office-laptop:48000/", 47999), "http://office-laptop:48000")
        self.assertEqual(f("HTTPS://Office-Laptop", 47999), "https://office-laptop")
        self.assertEqual(f("http://office-laptop", 47999), "http://office-laptop")

    def test_refused_without_raising(self):
        f = self.need("hub_address")
        texts = ["", "   ", None, 5, "office laptop", "office-laptop:0", "office-laptop:65536", "office-laptop:",
                 ":47999", "office-laptop:abc", "office-laptop/x", "\\\\office-laptop", "user@office-laptop",
                 "office-laptop?x=1", "office-laptop#x", "office-laptop\x00", "-office-laptop",
                 "ftp://office-laptop", "http://" + "u:p" + "@office-laptop", "http://office-laptop?x"]
        for text in texts:
            self.assertIsNone(f(text, 47999), repr(text))
        for p in (0, 65536, None, "47999", True):
            self.assertIsNone(f("office-laptop", p), repr(p))


class SlowWrite(Home):
    """Every tracker-machine.json write takes 0.3 s, so two unlocked writers overlap."""

    def slow(self):
        real = tracker._write_machine

        def slow_write(info):
            time.sleep(0.3)
            return real(info)
        m = unittest.mock.patch.object(tracker, "_write_machine", slow_write)
        m.start()
        self.addCleanup(m.stop)

    def together(self, *calls):
        out = {}

        def run(n, fn):
            out[n] = fn()
        threads = [threading.Thread(target=run, args=(n, fn)) for n, fn in enumerate(calls)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads))
        return [out.get(n) for n in range(len(calls))]


class MachineLock(SlowWrite):
    def test_two_joins_at_once_keep_both(self):
        self.machine()
        self.config({})
        store = self.need("hub_store")
        self.slow()
        r = self.together(lambda: store(A, TA, pending=C1), lambda: store(B, TB, pending=C2))
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {A: TA, B: TB})
        self.assertEqual(info["hub_pending"], {A: {"created": C1, "expired": False},
                                               B: {"created": C2, "expired": False}})
        self.assertEqual(sorted(h["url"] for h in self.read(self.mfile)["hubs"]), sorted([A, B]))
        self.assertEqual(r, [("added", ""), ("added", "")])
        self.assertEqual([n for n in self.files() if n.endswith(".tmp")], [])

    def test_upkeep_and_join_at_once_keep_both(self):
        self.machine()
        self.config({})
        store, clear = self.need("hub_store"), self.need("clear_pending")
        self.assertEqual(store(A, TA, pending=C1), ("added", ""))
        self.slow()
        r = self.together(lambda: clear(A), lambda: store(B, TB, pending=C2))
        info = self.read(self.mfile)
        self.assertEqual(r, ["", ("added", "")])
        self.assertEqual(info["hub_tokens"], {A: TA, B: TB})
        self.assertEqual(info["hub_pending"], {B: {"created": C2, "expired": False}})


class PendingJoin(Home):
    def test_survives_a_new_process(self):
        self.machine()
        self.assertEqual(self.need("hub_store")(A, TJ, pending=C1), ("added", ""))
        code = "import json, sys; sys.path.insert(0, sys.argv[1]); import tracker; " \
               "print(json.dumps(tracker.pending_joins()))"
        child = subprocess.Popen([sys.executable, "-c", code, ROOT], env=dict(os.environ), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8")
        out, _ = child.communicate(timeout=60)
        self.assertEqual(child.returncode, 0)
        self.assertEqual(json.loads(out), {A: {"created": C1, "expired": False}})
        info = self.read(self.mfile)
        self.assertNotIn(TJ, json.dumps(info["hub_pending"]))
        self.assertEqual(read_bytes(self.mfile).decode("utf-8").count(TJ), 1)

    def test_clear_after_accept(self):
        store, clear, pend = self.need("hub_store"), self.need("clear_pending"), self.need("pending_joins")
        self.machine()
        self.assertEqual(store(A, TJ, pending=C1), ("added", ""))
        self.assertEqual(store(B, TB, pending=C2), ("added", ""))
        self.assertEqual(clear("HTTP://Office-Laptop:47999/"), "")
        info = self.read(self.mfile)
        self.assertEqual(info["hub_pending"], {B: {"created": C2, "expired": False}})
        self.assertEqual(info["hub_tokens"], {A: TJ, B: TB})
        self.assertEqual([h["url"] for h in self.read(self.mfile)["hubs"]], [A, B])
        self.assertEqual(clear(B), "")
        self.assertNotIn("hub_pending", self.read(self.mfile))
        self.assertEqual(pend(), {})
        before = self.state()
        self.assertEqual(clear(A), "")
        self.assertEqual(self.state(), before)

    def test_expire_removes_hub_and_token_keeps_marker(self):
        store, expire, pend = self.need("hub_store"), self.need("expire_pending"), self.need("pending_joins")
        self.machine(hub_tokens={B: TB})
        self.config({"hubs": [{"url": B}]})
        store(A, TJ, pending=C1)
        self.assertEqual(expire(A), "")
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": B}])
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {B: TB})
        self.assertEqual(info["hub_pending"], {A: {"created": C1, "expired": True}})
        self.assertEqual(pend()[A], {"created": C1, "expired": True})
        lines = self.call("hub")[1].splitlines()
        self.assertTrue(any(line.startswith(B) for line in lines))
        self.assertFalse(any(line.startswith(A) for line in lines))
        for n in self.files():
            self.assertNotIn(TJ, read_bytes(os.path.join(self.home, n)).decode("utf-8", "replace"))
        self.assertNotIn(TJ, self.log_text())
        before = self.state()
        self.assertEqual(expire(A), "")
        self.assertEqual(self.state(), before)

    def test_expire_only_a_matching_waiting_join(self):
        store, expire, clear = self.need("hub_store"), self.need("expire_pending"), self.need("clear_pending")
        pend = self.need("pending_joins")
        self.assertEqual(expire(A), "")
        self.assertEqual(clear(A), "")
        self.assertEqual(pend(), {})
        self.assertFalse(os.path.exists(self.mfile))
        self.machine()
        store(A, TJ, pending=C2)
        before = self.state()
        self.assertEqual(expire(A, created=C1), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(expire(B), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        before = self.state()
        self.assertEqual(expire(A), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {A: TA})

    def test_new_code_and_leave_after_expiry(self):
        store, expire = self.need("hub_store"), self.need("expire_pending")
        unstore = self.need("hub_unstore")
        self.machine()
        store(A, TJ, pending=C1)
        expire(A)
        self.assertEqual(store(A, TA, pending=C2), ("added", ""))
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {A: TA})
        self.assertEqual(info["hub_pending"], {A: {"created": C2, "expired": False}})
        self.assertEqual(expire(A, created=C2), "")
        self.assertEqual(unstore(A), (True, ""))
        self.assertNotIn("hub_pending", self.read(self.mfile))
        store(A, TB, pending=C3)
        expire(A)
        code, out = self.call("hub", "--remove", A)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"Removed the pending join for {A} from {self.mfile}."])
        code, out = self.call("hub", "--remove", A)
        self.assertEqual(out.splitlines(), [f"Not configured: {A}"])

    def test_malformed_entries_are_skipped(self):
        pend = self.need("pending_joins")
        self.machine(hub_pending={"ftp://x": {"created": 1, "expired": False},
                                  "http://a:1": {"created": "x", "expired": False},
                                  "http://b:2": {"created": True, "expired": False},
                                  "http://c:3": {"created": 5},
                                  "HTTP://D:4/": {"created": 7, "expired": True},
                                  "http://e:5": [1],
                                  "http://f:6": {"created": -1, "expired": False}})
        self.assertEqual(pend(), {"http://d:4": {"created": 7, "expired": True}})
        self.machine(hub_pending="x")
        self.assertEqual(pend(), {})
        with open(self.mfile, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(pend(), {})


class StoreRefusals(Home):
    def test_bad_input_writes_nothing(self):
        store, unstore = self.need("hub_store"), self.need("hub_unstore")
        clear, expire = self.need("clear_pending"), self.need("expire_pending")
        self.machine(hub_tokens={B: TB})
        self.config({"hubs": [{"url": B}]})
        before = self.state()
        self.assertEqual(store("ftp://x", TJ), (None, BAD_ADDRESS("ftp://x")))
        self.assertEqual(store(A, "a b"), (None, "The token must be 1 to 512 visible ASCII characters (no spaces)."))
        for p in ("5", True, -1, 1.5):
            outcome, problem = store(A, TJ, pending=p)
            self.assertIsNone(outcome)
            self.assertTrue(problem)
            self.assertNotIn(TJ, problem)
        self.assertEqual(unstore("ftp://x"), (False, BAD_ADDRESS("ftp://x")))
        for fn in (clear, expire):
            problem = fn("ftp://x")
            self.assertTrue(problem)
            self.assertNotIn(TJ, problem)
        self.assertEqual(self.state(), before)
        with open(self.cfile, "w", encoding="utf-8") as f:
            f.write("{bad")
        before = self.state()
        outcome, problem = store(A, TJ, pending=C1)
        self.assertIsNone(outcome)
        self.assertIn("not valid JSON", problem)
        self.assertNotIn(TJ, problem)
        self.assertEqual(self.state(), before)

    def test_unreadable_machine_file_writes_nothing(self):
        store, unstore = self.need("hub_store"), self.need("hub_unstore")
        clear, expire, pend = self.need("clear_pending"), self.need("expire_pending"), self.need("pending_joins")
        self.config({})
        with open(self.mfile, "w", encoding="utf-8") as f:
            f.write("{")
        before = self.state()
        outcome, problem = store(A, TJ, pending=C1)
        self.assertIsNone(outcome)
        self.assertTrue(problem.startswith("Cannot read "), problem)
        self.assertTrue(clear(A).startswith("Cannot read "))
        self.assertTrue(expire(A).startswith("Cannot read "))
        removed, problem = unstore(A)
        self.assertFalse(removed)
        self.assertTrue(problem.startswith("Cannot read "), problem)
        self.assertEqual(pend(), {})
        self.assertEqual(self.state(), before)


FIREWALL_WINDOWS = "Firewall: run .\\install-hub.ps1 in PowerShell as administrator (once)"
HUB_OFF_LIST = "Hub mode: off (no machine added). Add one with: python tracker.py hub-serve --add-machine <label>"
HUB_ON_LINE = "Restart the page server (Settings > Server > Restart server) to turn hub mode on."
FLAG_ON_LINE = "Hub mode: on (no machine added yet)"
NO_WRITE_VERB = re.compile(r"\b(Set|New|Remove|Enable|Disable)-")


def PRODUCT_LINE(names):
    return f"{names} runs the firewall here: no Windows rule is needed; run the check above"


def done(rc, stdout):
    return subprocess.CompletedProcess(["x"], rc, stdout, "")


class HubServeLine(Home):
    def test_flag_only_hub_says_on(self):
        with unittest.mock.patch.object(th, "hub_mode", return_value=True):
            code, out = self.call("hub-serve")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], FLAG_ON_LINE)
        self.assertEqual(out.splitlines()[1:], ["Viewer key: none (create it with --viewer-key)"])
        self.assertFalse(os.path.exists(th.hub_path()))

    def test_off_and_counted_lines_unchanged(self):
        self.assertEqual(self.call("hub-serve")[1].splitlines()[0], HUB_OFF_LIST)
        with unittest.mock.patch.object(th, "hub_mode", return_value=False):
            self.assertEqual(self.call("hub-serve")[1].splitlines()[0], HUB_OFF_LIST)
        th.add_machine("office laptop")
        self.assertEqual(self.call("hub-serve")[1].splitlines()[0], "Hub mode: on (1 machine)")
        th.add_machine("home desktop")
        with unittest.mock.patch.object(th, "hub_mode", return_value=True):
            self.assertEqual(self.call("hub-serve")[1].splitlines()[0], "Hub mode: on (2 machines)")

    def test_flagged_hub_add_needs_no_restart_line(self):
        with unittest.mock.patch.object(th, "hub_mode", return_value=True):
            code, out = self.call("hub-serve", "--add-machine", "office laptop")
        self.assertEqual(code, 0)
        self.assertNotIn(HUB_ON_LINE, out.splitlines())


class FirewallLine(Home):
    def stub(self, **kw):
        m = unittest.mock.patch.object(tracker.subprocess, "run", **kw)
        mock = m.start()
        self.addCleanup(m.stop)
        return mock

    def test_product_named(self):
        with unittest.mock.patch.dict(os.environ, {"SystemRoot": "C:\\Win"}):
            run = self.stub(return_value=done(0, "Example Firewall\r\n"))
            self.assertEqual(self.need("firewall_products")(), ["Example Firewall"])
            self.assertEqual(self.need("firewall_line")(PORT, windows=True), PRODUCT_LINE("Example Firewall"))
        self.assertEqual(run.call_count, 2)
        argv = run.call_args[0][0]
        self.assertEqual(argv[0], os.path.join("C:\\Win", "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))
        self.assertIn("-NoProfile", argv)
        self.assertIn("-NonInteractive", argv)
        self.assertIn("root/SecurityCenter2", argv[-1])
        self.assertIn("FirewallProduct", argv[-1])
        self.assertIsNone(NO_WRITE_VERB.search(" ".join(argv)))
        kw = run.call_args[1]
        self.assertEqual(kw["timeout"], 5)
        self.assertIs(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["creationflags"], 0x08000000 if os.name == "nt" else 0)

    def test_two_products_and_odd_names(self):
        out = "\r\n".join(["Example Firewall", "Example Firewall", "Windows Defender Firewall", "\x07Other Guard",
                            "Z" * 200, "Fourth Guard"]) + "\r\n"
        self.stub(return_value=done(0, out))
        self.assertEqual(self.need("firewall_products")(), ["Example Firewall", "Other Guard", "Z" * 80])
        self.assertEqual(self.need("firewall_line")(PORT, windows=True),
                         PRODUCT_LINE("Example Firewall, Other Guard, " + "Z" * 80))

    def test_no_product_or_failed_query_gives_the_script_line(self):
        for result in (done(0, ""), done(0, "\r\n"), done(0, "Windows Firewall\r\n"),
                       done(0, "\ufeffWindows Defender Firewall\r\n")):
            self.stub(return_value=result)
            self.assertEqual(self.need("firewall_products")(), [])
            self.assertEqual(self.need("firewall_line")(PORT, windows=True), FIREWALL_WINDOWS)
        for kw in ({"return_value": done(1, "Example Firewall\r\n")},
                   {"side_effect": subprocess.TimeoutExpired(["x"], 5)}, {"side_effect": OSError("no powershell")}):
            self.stub(**kw)
            self.assertIsNone(self.need("firewall_products")())
            self.assertEqual(self.need("firewall_line")(PORT, windows=True), FIREWALL_WINDOWS)

    def test_off_windows_no_line_and_no_query(self):
        run = self.stub(return_value=done(0, "Example Firewall\r\n"))
        self.assertIsNone(self.need("firewall_line")(PORT, windows=False))
        self.assertEqual(run.call_count, 0)
        if os.name != "nt":
            self.assertIsNone(self.need("firewall_line")(PORT))
            self.assertEqual(run.call_count, 0)
        else:
            run.return_value = done(0, "")
            self.assertEqual(self.need("firewall_line")(PORT), FIREWALL_WINDOWS)
