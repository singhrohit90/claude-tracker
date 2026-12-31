"""Tests for plan 04.1-01 (SETUP-02, SETUP-04, SETUP-05, SETUP-09): the pairing code, accept_code, the hub flag and the
hub-made join code in tracker_hub.
Run: python -m unittest discover -s tests -p "test_setup_hub.py"

Every test runs in its own temp TRACKER_HOME, with HOME and USERPROFILE beside it and CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed; the host name is patched to office-laptop and tracker_web.PORT to 47999. No server is started,
no socket is opened and no real ~/.claude is read. Tokens are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import base64
import hashlib
import io
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_push as tp  # noqa: E402
import tracker_hub as th  # noqa: E402
import tracker_web  # noqa: E402  (only for the PORT patch)

NOW = 1796000000.0   # a fixed time in 2026
MID = "0123456789abcdef0123456789abcdef"
LAN = "192.0.2.10"
HOST = "office-laptop"
PORT = 47999
OK = (200, {"ok": True})
NO_TOKEN = (401, {"error": "token"})
ELSEWHERE = (403, {"error": "token bound to another machine"})


def api(name, fallback):
    """tracker_hub.<name>, or a stand-in returning fallback while it does not exist, so a test written first fails on
    its planned assertion and not on an attribute error."""
    if hasattr(th, name):
        return getattr(th, name)
    return lambda *a, **k: fallback


def wire(d):
    """The sender's exact bytes (tracker_push.post)."""
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def read_bytes(p):
    with open(p, "rb") as f:
        return f.read()


def read_json(p):
    return json.loads(read_bytes(p).decode("utf-8"))


def log_text():
    p = tracker.path("tracker.log")
    return read_bytes(p).decode("utf-8") if os.path.exists(p) else ""


def state_of(p):
    """The bytes and change time of a file, None when it does not exist."""
    return (read_bytes(p), os.stat(p).st_mtime_ns) if os.path.exists(p) else None


def sha256(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def doc(mid, label="home desktop"):
    d = {"format": 1, "machine": {"id": mid, "label": label, "timezone": "Europe/Paris"}, "version": "v0.0.0",
         "sent": "2026-12-14T08:00:00+00:00", "rows": []}
    if label is None:
        del d["machine"]["label"]
    return d


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test, the host name and the port patched."""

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
                  tracker.machine_path()):
            self.assert_inside(p)
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        host.start()
        self.addCleanup(host.stop)
        port = unittest.mock.patch.object(tracker_web, "PORT", PORT)
        port.start()
        self.addCleanup(port.stop)

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def entries(self):
        return read_json(th.hub_path())["machines"]

    def call(self, *args):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(["hub-serve", *args])
        return code, out.getvalue()

    def push(self, hub, token, mid, now=NOW):
        return hub.receive("Bearer " + token, wire(doc(mid)), LAN, now=now)

    def push_as(self, hub, token, mid, label, now):
        return hub.receive("Bearer " + token, wire(doc(mid, label)), LAN, now=now)

    def make(self, mid=MID, label="home desktop", created=None):
        """(code, token): a pairing code made as the joining machine makes it."""
        token = secrets.token_urlsafe(32)
        code = api("make_pair_code", "")(mid, label, token, int(NOW) if created is None else created)
        return code, token

    def absent(self, token, *texts):
        """True when the token is in none of the texts (a bool, so the token never reaches a failure message)."""
        return not any(token in x for x in texts)


class Tracer(Home):
    def test_code_accepted_without_restart(self):
        code, token = self.make()
        hub = th.Hub()
        self.assertEqual(self.push(hub, token, MID), NO_TOKEN)
        accepted = api("accept_code", (None, "tracker_hub.accept_code is missing"))(code, now=NOW + 60)
        self.assertEqual(accepted, ("home desktop", ""))
        self.assertEqual(self.entries(), [{"sha256": sha256(token), "label": "home desktop", "machine_id": MID,
                                           "created": tp.utc_iso(NOW + 60)}])
        self.assertEqual(self.push(hub, token, MID, now=NOW + 61), OK)   # the same Hub object: no restart
        self.assertEqual([(b["id"], b["label"]) for b in hub.view(now=NOW + 61)], [(MID, "home desktop")])
        self.assertEqual(self.push(hub, token, "m-other", now=NOW + 62), ELSEWHERE)
        self.assertTrue(self.absent(token, read_bytes(th.hub_path()).decode("utf-8"),
                                    read_bytes(th.store_path()).decode("utf-8"), log_text()))

    def test_code_round_trip(self):
        code, token = self.make()
        want = ({"version": 1, "machine_id": MID, "label": "home desktop", "token": token, "created": int(NOW)}, "")
        read = api("read_pair_code", (None, "tracker_hub.read_pair_code is missing"))
        for text in (code, code + "\r\n", "  " + code + " "):
            self.assertEqual(read(text, now=NOW), want)
        self.assertEqual((th.make_pair_code.__module__, th.read_pair_code.__module__), ("tracker_hub", "tracker_hub"))
        self.assertTrue(code.startswith(th.PAIR_CODE_PREFIX))
        self.assertRegex(code, r"^[A-Za-z0-9_-]+$")
        self.assertLessEqual(len(code), 200)


class JoinCodeFlow(Home):
    def test_join_code_accepted_on_first_push(self):
        made, problem = api("make_join_code", (None, "tracker_hub.make_join_code is missing"))(
            ["office-laptop", LAN], PORT, now=NOW)
        self.assertEqual(problem, "")
        self.assertEqual(set(made), {"code", "line", "ref", "label", "created", "valid_until"})
        self.assertEqual((made["label"], made["created"], made["valid_until"]),
                         ("", tp.utc_iso(NOW), tp.utc_iso(NOW + 900)))
        self.assertRegex(made["ref"], r"^[0-9a-f]{8}$")
        fields, problem = th.read_join(made["line"])
        self.assertEqual(problem, "")
        self.assertEqual((fields["hosts"], fields["port"]), (["office-laptop", LAN], PORT))
        token = fields["token"]
        self.assertEqual(made["code"], th.JOIN_CODE_PREFIX + token)
        self.assertEqual(th.read_join("office-laptop", made["code"]),
                         ({"hosts": ["office-laptop"], "port": None, "token": token}, ""))
        self.assertTrue(made["line"].startswith(th.JOIN_LINE_PREFIX))
        self.assertRegex(made["line"], r"^[A-Za-z0-9_-]+$")
        self.assertEqual(self.entries(), [{"sha256": sha256(token), "label": "", "machine_id": None,
                                           "created": tp.utc_iso(NOW), "pending": True, "ref": made["ref"]}])
        self.assertIs(th.read_hub()[0]["machines"][0]["pending"], True)
        self.assertEqual(th.machine_list(), ([], ""))
        self.assertIs(th.hub_mode(), False)
        self.assertEqual(th.pending_codes(now=NOW + 1),
                         ([{"ref": made["ref"], "label": "", "created": tp.utc_iso(NOW),
                            "valid_until": tp.utc_iso(NOW + 900)}], ""))

        hub = th.Hub()
        self.assertEqual(self.push_as(hub, token, MID, "home desktop", NOW + 30), OK)
        self.assertEqual(self.entries(), [{"sha256": sha256(token), "label": "home desktop", "machine_id": MID,
                                           "created": tp.utc_iso(NOW)}])
        self.assertEqual(th.pending_codes(now=NOW + 31), ([], ""))
        self.assertEqual([(b["id"], b["label"]) for b in hub.view(now=NOW + 31)], [(MID, "home desktop")])
        listed = th.machine_list()[0]
        self.assertEqual([e["label"] for e in listed], ["home desktop"])
        before = self.entries()
        self.assertEqual(self.push_as(hub, token, "m-other", "work laptop", NOW + 32), ELSEWHERE)   # accepted once
        self.assertEqual(self.entries(), before)
        self.assertTrue(self.absent(token, read_bytes(th.hub_path()).decode("utf-8"),
                                    read_bytes(th.store_path()).decode("utf-8"), log_text()))


# ---------------------------------------------------------------- task 2: refusals and join-code rules

MALFORMED = ("This is not a whole pairing code: copy the full line from Hub setup on the joining machine and paste it "
             "here.")
VERSION = ("This pairing code comes from another version of the tracker: update the tracker on both machines, then "
           "make a new code.")
EXPIRED = ("This pairing code has expired (a code is valid for 15 minutes): make a new code on the joining machine.")
FUTURE = ("This pairing code is dated in the future: check the date and time on both machines, then make a new "
          "code.")
OWN = "This code was made on this machine: make it in Hub setup on the joining machine, then paste it here."
REUSED = "This pairing code was already used: make a new code on the joining machine."
PAIR_WRONG_BOX = ("This is a join code made by this hub: use it in Join hub on the joining machine, not in Add a "
                  "machine.")
JOIN_MALFORMED = ("This join code is not whole: copy the code or the whole line again from Make a join code on the "
                  "hub.")
JOIN_NEED_ADDRESS = ("A join code needs the hub's address: paste the whole line from Make a join code, or type the "
                     "hub's name and put the code in the Join code box.")
JOIN_TWO_CODES = "The line already holds its join code: leave the Join code box empty."
JOIN_WRONG_BOX = ("This is a pairing code made by Join hub: paste it into Add a machine on the hub, not into Join "
                  "hub.")
LABEL_PROBLEM = "A label is 1 to 24 characters, no control characters."
LOCKED = "another process is changing it"
TOK43 = "k" * 21 + "-" + "K" * 21
DROP = object()


def ON_HUB(label):
    return f'The joining machine is already on this hub as "{label}": Remove it first, then make a new code.'


def LABEL_USED(label):
    return f'A machine labelled "{label}" already exists.'


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def raw_code(obj):
    """A hand-made pairing code (the default ensure_ascii lets a lone surrogate travel as an escape)."""
    return th.PAIR_CODE_PREFIX + b64(json.dumps(obj, separators=(",", ":")).encode("utf-8"))


def raw_line(obj):
    return th.JOIN_LINE_PREFIX + b64(json.dumps(obj, separators=(",", ":")).encode("utf-8"))


def good(**over):
    d = {"v": 1, "m": MID, "l": "home desktop", "k": TOK43, "c": int(NOW)}
    d.update(over)
    return {k: v for k, v in d.items() if v is not DROP}


def line_of(**over):
    d = {"v": 1, "a": ["office-laptop", LAN], "p": PORT, "k": TOK43}
    d.update(over)
    return {k: v for k, v in d.items() if v is not DROP}


class Codec(Home):
    def test_constants(self):
        self.assertEqual((th.PAIR_CODE_TTL, th.PAIR_CODE_FUTURE, th.PAIR_CODE_VERSION), (900, 120, 1))
        self.assertRegex(th.PAIR_CODE_PREFIX, r"^[A-Za-z0-9_-]+$")
        self.assertTrue(1000 <= th.PAIR_CODE_MAX <= 9000)

    def test_malformed_shapes(self):
        code, _ = self.make()
        i = len(th.PAIR_CODE_PREFIX) + 19
        pad = "A" * (th.PAIR_CODE_MAX + 1 - len(code))
        bad = [None, 5, b"bytes", object(), "", "   ", code[len(th.PAIR_CODE_PREFIX):], th.PAIR_CODE_PREFIX,
               code[:i] + "!" + code[i + 1:], code[:i] + " " + code[i + 1:], th.PAIR_CODE_PREFIX + "A",
               th.PAIR_CODE_PREFIX + b64(b"\xff\xfe"), th.PAIR_CODE_PREFIX + b64(b"not json"),
               th.PAIR_CODE_PREFIX + b64(b"[]"), th.PAIR_CODE_PREFIX + b64(b"NaN"),
               th.PAIR_CODE_PREFIX + b64(b"[" * 760 + b"]" * 760), code + pad]
        for n, x in enumerate(bad):
            with self.subTest(n=n):
                self.assertEqual(th.read_pair_code(x, now=NOW), (None, MALFORMED))
                self.assertEqual(th.accept_code(x, now=NOW), (None, MALFORMED))
        self.assertEqual(os.listdir(self.home), [])

    def test_field_rules(self):
        refused = [dict(v=True), dict(v=1.0), dict(v="1"), dict(v=DROP), dict(m=DROP), dict(m=5), dict(m=""),
                   dict(m="x" * 129), dict(m="\ud800"), dict(l=""), dict(l="x" * 25), dict(l="a\tb"),
                   dict(l="\ud800"), dict(k=DROP), dict(k="a" * 42), dict(k="a" * 21 + " " + "a" * 21),
                   dict(k="a" * 513), dict(k=5), dict(c=DROP), dict(c=True), dict(c=1.5), dict(c="1796000000")]
        for over in refused:
            with self.subTest(over=sorted(over)):
                self.assertEqual(th.read_pair_code(raw_code(good(**over)), now=NOW), (None, MALFORMED))
        for over in (dict(m="x" * 128), dict(k="a" * 43), dict(k="a" * 512)):
            with self.subTest(over=sorted(over)):
                self.assertEqual(th.read_pair_code(raw_code(good(**over)), now=NOW)[1], "")

    def test_unknown_version(self):
        for over in (dict(v=2), dict(v=0), dict(v=2, c=0)):
            self.assertEqual(th.read_pair_code(raw_code(good(**over)), now=NOW), (None, VERSION))
            self.assertEqual(th.accept_code(raw_code(good(**over)), now=NOW), (None, VERSION))

    def test_age_boundaries(self):
        def read(c):
            return th.read_pair_code(raw_code(good(c=c)), now=NOW)
        self.assertEqual(read(int(NOW) - 900)[1], "")
        self.assertEqual(read(int(NOW) - 901), (None, EXPIRED))
        self.assertEqual(read(int(NOW) + 120)[1], "")
        self.assertEqual(read(int(NOW) + 121), (None, FUTURE))
        self.assertEqual(read(-5), (None, EXPIRED))

    def test_age_reads_the_constants(self):
        def read(c):
            return th.read_pair_code(raw_code(good(c=c)), now=NOW)
        with unittest.mock.patch.object(th, "PAIR_CODE_TTL", 60):
            self.assertTrue(read(int(NOW) - 61)[1].startswith("This pairing code has expired"))
            self.assertEqual(read(int(NOW) - 60)[1], "")
        with unittest.mock.patch.object(th, "PAIR_CODE_FUTURE", 10):
            self.assertEqual(read(int(NOW) + 11), (None, FUTURE))
            self.assertEqual(read(int(NOW) + 10)[1], "")

    def test_encoder_refuses_bad_arguments(self):
        c = int(NOW)
        bad = [(5, "home desktop", TOK43, c), ("", "home desktop", TOK43, c), ("x" * 129, "home desktop", TOK43, c),
               ("\ud800", "home desktop", TOK43, c), (MID, 5, TOK43, c), (MID, "", TOK43, c),
               (MID, "x" * 25, TOK43, c), (MID, "a\tb", TOK43, c), (MID, "\ud800", TOK43, c),
               (MID, "home desktop", "a" * 42, c), (MID, "home desktop", "a" * 513, c),
               (MID, "home desktop", 5, c), (MID, "home desktop", TOK43, -1), (MID, "home desktop", TOK43, True),
               (MID, "home desktop", TOK43, 1.5), (MID, "home desktop", TOK43, "1")]
        for args in bad:
            with self.subTest(args=len(str(args))):
                with self.assertRaises(ValueError) as ctx:
                    th.make_pair_code(*args)
                self.assertFalse(any(isinstance(a, str) and len(a) > 20 and a in str(ctx.exception) for a in args))
        self.assertTrue(th.make_pair_code(MID, "home desktop", TOK43, c).startswith(th.PAIR_CODE_PREFIX))
        self.assertTrue(th.make_pair_code("m", "x", "a" * 512, 0).startswith(th.PAIR_CODE_PREFIX))

    def test_long_and_non_ascii_fields_fit(self):
        code = th.make_pair_code("€" * 128, "試" * 24, "a" * 512, int(NOW))
        self.assertLessEqual(len(code), th.PAIR_CODE_MAX)
        self.assertEqual(th.read_pair_code(code, now=NOW),
                         ({"version": 1, "machine_id": "€" * 128, "label": "試" * 24, "token": "a" * 512,
                           "created": int(NOW)}, ""))
        mixed = th.make_pair_code(MID, "Büro 試験", TOK43, int(NOW))
        self.assertEqual(th.read_pair_code(mixed, now=NOW)[0]["label"], "Büro 試験")


class Refusals(Home):
    def clean(self, token, code, *problems):
        """True when neither the token nor the code is in a problem or in the log (a bool, so none reaches a message)."""
        return not any(token in p or code in p for p in problems) and token not in log_text()

    def test_reused_code_refused(self):
        code, token = self.make()
        self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        before = state_of(th.hub_path())
        got = api("accept_code", (None, ""))(code, now=NOW + 1)
        self.assertEqual(got, (None, REUSED))
        self.assertEqual(state_of(th.hub_path()), before)
        self.assertEqual(len(self.entries()), 1)
        self.assertTrue(self.clean(token, code, got[1]))

    def test_same_token_other_label_refused(self):
        code, token = self.make()
        self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        again = th.make_pair_code("m-2", "work", token, int(NOW))
        self.assertEqual(th.accept_code(again, now=NOW), (None, REUSED))
        self.assertEqual(len(self.entries()), 1)

    def test_machine_id_on_hub(self):
        token = th.add_machine("office laptop")[0]
        self.assertEqual(self.push(th.Hub(), token, "m-office"), OK)
        code, _ = self.make(mid="m-office")
        before = state_of(th.hub_path())
        self.assertEqual(th.accept_code(code, now=NOW), (None, ON_HUB("office laptop")))
        self.assertEqual(state_of(th.hub_path()), before)
        mine, mine_token = self.make()
        self.assertEqual(th.accept_code(mine, now=NOW), ("home desktop", ""))
        self.assertEqual(self.push(th.Hub(), mine_token, MID), OK)   # only a machine that pushed keeps its place
        before = state_of(th.hub_path())
        second, _ = self.make(label="home desktop 2")
        self.assertEqual(th.accept_code(second, now=NOW), (None, ON_HUB("home desktop")))
        self.assertEqual(state_of(th.hub_path()), before)

    def test_made_on_the_hub_refused(self):
        info = tracker.ensure_machine()
        code, token = self.make(mid=info["id"])
        got = th.accept_code(code, now=NOW)
        self.assertEqual(got, (None, OWN))
        self.assertFalse(os.path.exists(th.hub_path()))
        self.assertFalse(os.path.exists(os.path.join(tracker.default_home(), th.LOCK_FILE)))
        self.assertTrue(self.clean(token, code, got[1]))

    def test_label_already_used(self):
        th.add_machine("office laptop")
        code, _ = self.make(mid="m-new", label="Office Laptop ")
        before = state_of(th.hub_path())
        self.assertEqual(th.accept_code(code, now=NOW), (None, LABEL_USED("Office Laptop")))
        self.assertEqual(state_of(th.hub_path()), before)

    def test_failed_read_back_is_not_a_reuse(self):
        code, token = self.make()
        real, calls = th._read_text, []

        def unreadable_once(path):
            calls.append(path)
            return (None, "Access is denied") if len(calls) == 2 else real(path)
        with unittest.mock.patch.object(th, "_read_text", unreadable_once):
            self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(th.accept_code(code, now=NOW), (None, REUSED))

    def test_lock_held_changes_nothing(self):
        code, token = self.make()
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3):
            with th._hub_write_lock():
                got, problem = th.accept_code(code, now=NOW)
        self.assertIsNone(got)
        self.assertIn(LOCKED, problem)
        self.assertFalse(os.path.exists(th.hub_path()))
        th.add_machine("office laptop")
        before = state_of(th.hub_path())
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3):
            with th._hub_write_lock():
                self.assertIn(LOCKED, th.accept_code(code, now=NOW)[1])
        self.assertEqual(state_of(th.hub_path()), before)

    def test_broken_hub_file(self):
        code, _ = self.make()
        with open(th.hub_path(), "wb") as f:
            f.write(b"{")
        got, problem = th.accept_code(code, now=NOW)
        self.assertIsNone(got)
        self.assertTrue(problem.startswith("tracker-hub.json cannot be read"))
        self.assertEqual(read_bytes(th.hub_path()), b"{")

    def test_refusals_never_show_the_token(self):
        tokens, problems = [], []

        def refuse(code, token):
            tokens.append((token, code))
            got, problem = th.accept_code(code, now=NOW)
            self.assertIsNone(got)
            problems.append(problem)
        code, token = self.make()
        refuse(code[:-5], token)
        refuse(raw_code(good(v=2)), TOK43)
        refuse(raw_code(good(c=int(NOW) - 1000)), TOK43)
        refuse(raw_code(good(c=int(NOW) + 500)), TOK43)
        own = tracker.ensure_machine()["id"]
        code, token = self.make(mid=own)
        refuse(code, token)
        code, token = self.make()
        self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        refuse(code, token)
        self.assertEqual(self.push(th.Hub(), token, MID), OK)
        code, token = self.make(mid=MID)
        refuse(code, token)   # a new token, but the machine id is on the hub
        th.add_machine("office laptop")
        code, token = self.make(mid="m-new", label="office laptop")
        refuse(code, token)
        self.assertEqual(len(problems), 8)
        for (token, code), p in zip(tokens, problems):
            self.assertTrue(self.clean(token, code, p))
        self.assertTrue(all(p for p in problems))


class JoinCodeRules(Home):
    def made_code(self, label="", now=NOW, hosts=("office-laptop",)):
        made, problem = th.make_join_code(list(hosts), PORT, label, now=now)
        self.assertEqual(problem, "")
        return made, made["code"][len(th.JOIN_CODE_PREFIX):]

    def labels(self):
        return [e["label"] for e in self.entries()]

    def write_hub(self, machines):
        with open(th.hub_path(), "w", encoding="utf-8") as f:
            json.dump({"machines": machines}, f)

    def test_line_and_code_forms(self):
        tok, other = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        line = th.make_join_line(["office-laptop", LAN], PORT, tok)
        code = th.JOIN_CODE_PREFIX + tok
        want = ({"hosts": ["office-laptop", LAN], "port": PORT, "token": tok}, "")
        self.assertEqual(th.read_join(line), want)
        self.assertEqual(th.read_join("  " + line + "\r\n"), want)
        self.assertEqual(th.read_join(line, code), want)
        self.assertEqual(th.read_join("", line), want)   # the whole line in the right box, the left box empty
        self.assertEqual(th.read_join("  ", "  " + line + "\r\n"), want)
        self.assertEqual(th.read_join(line, th.JOIN_CODE_PREFIX + other), (None, JOIN_TWO_CODES))
        self.assertEqual(th.read_join("office-laptop"), (None, ""))
        self.assertEqual(th.read_join("http://office-laptop:47400", "  "), (None, ""))
        self.assertEqual(th.read_join(code), (None, JOIN_NEED_ADDRESS))
        pair = th.make_pair_code(MID, "home desktop", tok, int(NOW))
        self.assertEqual(th.read_join(pair), (None, JOIN_WRONG_BOX))
        self.assertEqual(th.read_join("office-laptop", pair), (None, JOIN_WRONG_BOX))
        self.assertEqual(th.accept_code(code, now=NOW), (None, PAIR_WRONG_BOX))
        self.assertEqual(th.accept_code(line, now=NOW), (None, PAIR_WRONG_BOX))
        self.assertFalse(os.path.exists(th.hub_path()))
        self.assertEqual((th.make_join_line.__module__, th.read_join.__module__), ("tracker_hub", "tracker_hub"))

    def test_malformed_lines(self):
        tok = secrets.token_urlsafe(32)
        line = th.make_join_line(["office-laptop", LAN], PORT, tok)
        i = len(th.JOIN_LINE_PREFIX) + 19
        many = ["host%d" % n for n in range(th.JOIN_HOSTS_MAX + 1)]
        bad = [th.JOIN_LINE_PREFIX, line[:i] + "!" + line[i + 1:], line[:i] + " " + line[i + 1:],
               th.JOIN_LINE_PREFIX + "A", th.JOIN_LINE_PREFIX + b64(b"\xff\xfe"),
               th.JOIN_LINE_PREFIX + b64(b"not json"), th.JOIN_LINE_PREFIX + b64(b"[]"),
               th.JOIN_LINE_PREFIX + b64(b"[" * 760 + b"]" * 760)]
        bad += [raw_line(line_of(**over)) for over in (
            dict(v=2), dict(v=DROP), dict(a=[]), dict(a=many), dict(a=[""]), dict(a=["a b"]), dict(a=["-x"]),
            dict(a=["x" * 254]), dict(a=[5]), dict(p=0), dict(p=65536), dict(p="47999"), dict(p=True),
            dict(k="a" * 42))]
        bad.append(line + "A" * (th.JOIN_LINE_MAX + 1 - len(line)))
        for n, x in enumerate(bad):
            with self.subTest(n=n):
                self.assertEqual(th.read_join(x), (None, JOIN_MALFORMED))
        for c in (th.JOIN_CODE_PREFIX + "a" * 42, "hello"):
            self.assertEqual(th.read_join("office-laptop", c), (None, JOIN_MALFORMED))
        hosts = ["office-laptop"]
        refused = [(["a b"], PORT, tok), ([], PORT, tok), ("office-laptop", PORT, tok), ([5], PORT, tok),
                   (many, PORT, tok), (hosts, 0, tok), (hosts, 65536, tok), (hosts, "47999", tok),
                   (hosts, True, tok), (hosts, PORT, "a" * 42), (hosts, PORT, 5)]
        for args in refused:
            with self.assertRaises(ValueError) as ctx:
                th.make_join_line(*args)
            self.assertFalse(tok in str(ctx.exception))
        for host in ("office-laptop", LAN, "a.b_c-1"):
            self.assertIs(th.valid_join_host(host), True)
        for host in ("", "-x", ".x", "a b", "x" * 254, 5):
            self.assertIs(th.valid_join_host(host), False)
        self.assertEqual(os.listdir(self.home), [])

    def test_expired_code_refused_and_removed(self):
        m1, tok1 = self.made_code()
        hub = th.Hub()
        self.assertEqual(self.push_as(hub, tok1, MID, "home desktop", NOW + 900), OK)
        m2, tok2 = self.made_code()
        self.assertIs(hub.authorize("Bearer " + tok2, LAN, now=NOW + 901), False)
        self.assertEqual(self.push_as(hub, tok2, "m-2", "work laptop", NOW + 901), NO_TOKEN)
        self.assertEqual([e["sha256"] for e in self.entries()], [sha256(tok1)])
        self.assertEqual(log_text().count("expired join code"), 1)
        self.assertFalse(tok2 in log_text())
        future = secrets.token_urlsafe(32)
        garbage = secrets.token_urlsafe(32)
        stamp = {"machine_id": None, "pending": True}
        self.write_hub([dict(stamp, sha256=sha256(future), label="", created=tp.utc_iso(NOW + 121), ref="0a1b2c3d"),
                        dict(stamp, sha256=sha256(garbage), label="", created="garbage", ref="1a1b2c3d")])
        self.assertEqual(self.push_as(th.Hub(), future, MID, "home desktop", NOW), NO_TOKEN)
        self.assertEqual(self.push_as(th.Hub(), garbage, MID, "home desktop", NOW), NO_TOKEN)
        self.assertEqual(self.entries(), [])
        self.write_hub([])
        old, _ = self.made_code()
        before = state_of(th.hub_path())
        self.assertEqual(th.pending_codes(now=NOW + 901), ([], ""))
        self.assertEqual(state_of(th.hub_path()), before)
        new, _ = self.made_code(now=NOW + 901)
        self.assertEqual([e["ref"] for e in self.entries()], [new["ref"]])
        with unittest.mock.patch.object(th, "PAIR_CODE_TTL", 60):
            m3, tok3 = self.made_code()
            self.assertEqual(self.push_as(th.Hub(), tok3, "m-3", "home desktop", NOW + 61), NO_TOKEN)

    def test_reuse_and_labels(self):
        hub = th.Hub()
        m, tok = self.made_code(label="work laptop")
        self.assertEqual(self.push_as(hub, tok, "m-1", "home desktop", NOW + 1), OK)
        self.assertEqual(self.labels(), ["work laptop"])
        self.assertEqual(self.push_as(hub, tok, "m-other", "x", NOW + 2), ELSEWHERE)
        self.assertEqual([e["machine_id"] for e in self.entries()], ["m-1"])
        th.add_machine("home desktop")
        for mid, want in (("m-2", "Home Desktop 2"), ("m-3", "Home Desktop 3")):
            _, tok = self.made_code()
            self.assertEqual(self.push_as(hub, tok, mid, " Home Desktop ", NOW + 3), OK)
            self.assertEqual(self.labels()[-1], want)
        th.add_machine("x" * 24)
        _, tok = self.made_code()
        self.assertEqual(self.push_as(hub, tok, "m-4", "x" * 24, NOW + 3), OK)
        self.assertEqual(self.labels()[-1], "x" * 22 + " 2")
        for mid, label, want in (("m-5", "a\tb", "new machine"), ("m-6", None, "new machine 2")):
            _, tok = self.made_code()
            self.assertEqual(self.push_as(hub, tok, mid, label, NOW + 3), OK)
            self.assertEqual(self.labels()[-1], want)
        before = state_of(th.hub_path())
        self.assertEqual(th.make_join_code(["office-laptop"], PORT, "a\tb", now=NOW), (None, LABEL_PROBLEM))
        self.assertEqual(th.make_join_code(["office-laptop"], PORT, "Work Laptop", now=NOW),
                         (None, LABEL_USED("Work Laptop")))
        self.assertEqual(state_of(th.hub_path()), before)
        self.made_code(label="spare")
        self.assertEqual(th.add_machine("Spare"), (None, LABEL_USED("Spare")))
        _, tok = self.made_code()
        self.assertEqual(self.push_as(hub, tok, "m-7", "SPARE", NOW + 3), OK)
        self.assertEqual(self.labels()[-1], "SPARE 2")
        open_code, tok = self.made_code()
        self.assertEqual(self.push_as(hub, tok, "m-1", "home desktop", NOW + 4), (403, {"error": "this machine is already listed on the hub"}))
        self.assertIn(open_code["ref"], [c["ref"] for c in th.pending_codes(now=NOW + 5)[0]])

    def test_cancel_and_list(self):
        self.assertEqual(th.cancel_join_code("ffffffff"), (False, ""))
        self.assertEqual(os.listdir(self.home), [])
        m1, tok1 = self.made_code()
        m2, tok2 = self.made_code(label="spare")
        codes, problem = th.pending_codes(now=NOW + 1)
        self.assertEqual(problem, "")
        self.assertEqual(codes, [{"ref": m1["ref"], "label": "", "created": tp.utc_iso(NOW),
                                  "valid_until": tp.utc_iso(NOW + 900)},
                                 {"ref": m2["ref"], "label": "spare", "created": tp.utc_iso(NOW),
                                  "valid_until": tp.utc_iso(NOW + 900)}])
        self.assertFalse(any(x in repr(codes) for x in (tok1, tok2, "sha256")))
        self.assertEqual(th.cancel_join_code(m1["ref"]), (True, ""))
        self.assertEqual([c["ref"] for c in th.pending_codes(now=NOW + 1)[0]], [m2["ref"]])
        for ref in (m1["ref"], "ffffffff", "", None, 5):
            self.assertEqual(th.cancel_join_code(ref), (False, ""))
        self.assertEqual(self.push_as(th.Hub(), tok1, MID, "home desktop", NOW + 2), NO_TOKEN)
        self.assertEqual(self.push_as(th.Hub(), tok2, MID, "ignored", NOW + 2), OK)
        self.assertEqual(th.cancel_join_code(m2["ref"]), (False, ""))
        self.assertEqual((self.labels(), [e["machine_id"] for e in self.entries()]), (["spare"], [MID]))
        m3, _ = self.made_code()
        before = state_of(th.hub_path())
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3):
            with th._hub_write_lock():
                got, problem = th.cancel_join_code(m3["ref"])
        self.assertFalse(got)
        self.assertIn(LOCKED, problem)
        self.assertEqual(state_of(th.hub_path()), before)

    def test_join_code_never_shows_the_token(self):
        made, tok = self.made_code()
        code, line = made["code"], made["line"]
        other = secrets.token_urlsafe(32)
        problems = [th.read_join(line, th.JOIN_CODE_PREFIX + other)[1], th.read_join(code)[1],
                    th.read_join("office-laptop", code[:-1])[1], th.read_join(line[:-3])[1],
                    th.read_join(th.make_pair_code(MID, "home desktop", tok, int(NOW)))[1],
                    th.accept_code(code, now=NOW)[1], th.accept_code(line, now=NOW)[1],
                    th.make_join_code(["office-laptop"], PORT, "a\tb", now=NOW)[1],
                    th.make_join_code(["office-laptop"], PORT, made["label"] or "x" * 25, now=NOW)[1]]
        for args in ((["a b"], PORT, tok), (["office-laptop"], 0, tok), (["office-laptop"], PORT, tok[:42])):
            with self.assertRaises(ValueError) as ctx:
                th.make_join_line(*args)
            problems.append(str(ctx.exception))
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3):
            with th._hub_write_lock():
                problems.append(th.cancel_join_code(made["ref"])[1])
        self.assertFalse(any(tok in p or code in p or line in p for p in problems))
        data = read_bytes(th.hub_path()).decode("utf-8")
        self.assertTrue(sha256(tok) in data and not any(x in data for x in (tok, code, line)))
        self.assertNotIn(made["ref"], tok)
        self.assertEqual(self.push_as(th.Hub(), tok, MID, "home desktop", NOW + 901), NO_TOKEN)   # expired: removed
        again, tok2 = self.made_code()
        self.assertEqual(th.cancel_join_code(again["ref"]), (True, ""))
        logged = log_text()
        self.assertFalse(any(x in logged for x in (tok, code, line, tok2, again["code"], again["line"])))


# ---------------------------------------------------------------- task 3: the hub flag and pending entries

def write_hub_file(obj):
    with open(th.hub_path(), "w", encoding="utf-8") as f:
        json.dump(obj, f)


def patch_sockets(case):
    """Patch every way to open a connection so that a call fails; the mocks, to count their calls."""
    mocks = []
    for owner, name in ((socket.socket, "connect"), (socket.socket, "bind"), (socket.socket, "listen"),
                        (socket, "create_connection")):
        p = unittest.mock.patch.object(owner, name, side_effect=AssertionError("network used"))
        mocks.append(p.start())
        case.addCleanup(p.stop)
    return mocks


class HubFlag(Home):
    def test_flag_turns_hub_mode_on(self):
        self.assertEqual(api("set_hub_flag", "tracker_hub.set_hub_flag is missing")(True), "")
        self.assertEqual(read_json(th.hub_path()), {"machines": [], "hub": True})
        self.assertIs(th.hub_flag(), True)
        self.assertIs(th.hub_mode(), True)
        self.assertEqual(th.read_hub(), ({"machines": [], "viewer_key": None}, ""))
        before = state_of(th.hub_path())
        self.assertEqual(th.set_hub_flag(True), "")
        self.assertEqual(state_of(th.hub_path()), before)

    def test_reads_create_nothing(self):
        self.assertIs(th.hub_flag(), False)
        self.assertIs(th.hub_mode(), False)
        self.assertEqual(th.set_hub_flag(False), "")
        self.assertEqual(os.listdir(self.home), [])

    def test_flag_values_written_by_hand(self):
        for value in (1, "true", False, None):
            write_hub_file({"machines": [], "hub": value})
            self.assertIs(th.hub_flag(), False)
            self.assertIs(th.hub_mode(), False)
        with open(th.hub_path(), "wb") as f:
            f.write(b"{")
        self.assertIs(th.hub_flag(), False)
        self.assertIs(th.hub_mode(), False)
        self.assertTrue(th.set_hub_flag(True).startswith("tracker-hub.json cannot be read"))
        self.assertEqual(read_bytes(th.hub_path()), b"{")

    def test_flag_kept_by_every_other_write(self):
        write_hub_file({"machines": [], "note": "kept"})
        self.assertEqual(th.set_hub_flag(True), "")

        def kept():
            data = read_json(th.hub_path())
            return (data.get("hub"), data.get("note"))
        self.assertEqual(kept(), (True, "kept"))
        token = th.add_machine("office laptop")[0]
        self.assertEqual(kept(), (True, "kept"))
        self.assertEqual(self.push(th.Hub(), token, "m-office"), OK)   # the bind
        self.assertEqual(kept(), (True, "kept"))
        code, _ = self.make()
        self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        self.assertEqual(kept(), (True, "kept"))
        th.viewer_key(new=True)
        self.assertEqual(kept(), (True, "kept"))
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual(kept(), (True, "kept"))

    def test_stop_keeps_machines(self):
        th.add_machine("office laptop")
        self.assertEqual(th.set_hub_flag(True), "")
        self.assertEqual(th.set_hub_flag(False), "")
        self.assertNotIn("hub", read_json(th.hub_path()))
        self.assertEqual(len(self.entries()), 1)
        self.assertIs(th.hub_flag(), False)
        self.assertIs(th.hub_mode(), True)
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertIs(th.hub_mode(), False)
        before = state_of(th.hub_path())
        self.assertEqual(th.set_hub_flag(False), "")
        self.assertEqual(state_of(th.hub_path()), before)

    def test_flag_lock_held(self):
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3):
            self.assertEqual(th.set_hub_flag(True), "")
            before = read_bytes(th.hub_path())
            with th._hub_write_lock():
                self.assertIn(LOCKED, th.set_hub_flag(False))
            self.assertEqual(read_bytes(th.hub_path()), before)
            write_hub_file({"machines": []})
            before = read_bytes(th.hub_path())
            with th._hub_write_lock():
                self.assertIn(LOCKED, th.set_hub_flag(True))
            self.assertEqual(read_bytes(th.hub_path()), before)

    def test_cli_follows_the_flag(self):
        self.assertEqual(th.set_hub_flag(True), "")
        code, text = self.call("--add-machine", "office laptop")
        self.assertEqual(code, 0)
        self.assertNotIn("to turn hub mode on.", text)
        code, text = self.call("--viewer-key")
        self.assertEqual(code, 0)
        self.assertNotIn("Hub mode is off", text)
        code, text = self.call("--remove-machine", "office laptop")
        self.assertEqual(code, 0)
        self.assertNotIn("to turn hub mode off.", text)
        self.assertIs(th.hub_mode(), True)

    def test_docstring_names_flag_and_code(self):
        self.assertIn('"hub": true', th.__doc__)
        self.assertIn("pairing code", th.__doc__)


class Isolation(Home):
    def test_opens_no_socket(self):
        mocks = patch_sockets(self)
        code = th.make_pair_code(MID, "home desktop", TOK43, int(NOW))
        self.assertEqual(th.read_pair_code(code, now=NOW)[1], "")
        self.assertEqual(th.accept_code(code, now=NOW), ("home desktop", ""))
        self.assertIs(th.hub_flag(), False)
        self.assertEqual(th.set_hub_flag(True), "")
        self.assertIs(th.hub_flag(), True)
        self.assertEqual(th.set_hub_flag(False), "")
        self.assertIs(th.hub_mode(), True)
        self.assertEqual([m.call_count for m in mocks], [0, 0, 0, 0])

    def test_paths_inside_the_temp_root(self):
        for p in (th.hub_path(), th.store_path(), tracker.path("tracker.log"), tracker.machine_path(),
                  os.path.join(tracker.default_home(), th.LOCK_FILE)):
            self.assert_inside(p)
        self.assertEqual(tracker_web.PORT, PORT)
        self.assertEqual(socket.gethostname(), HOST)


class PendingEntries(Home):
    def test_files_from_before_are_read_unchanged(self):
        h1, h2, key = sha256("one"), sha256("two"), "v" * 43
        before = [{"sha256": h1, "label": "office laptop", "machine_id": "m-office", "created": tp.utc_iso(NOW)},
                  {"sha256": h2, "label": "home desktop", "machine_id": None, "created": tp.utc_iso(NOW)}]
        write_hub_file({"machines": before, "viewer_key": key})
        self.assertEqual(th.read_hub(), ({"machines": before, "viewer_key": key}, ""))
        self.assertEqual([e["label"] for e in th.machine_list()[0]], ["office laptop", "home desktop"])
        self.assertIs(th.hub_mode(), True)
        self.assertEqual(th.add_machine("work laptop")[1], "")
        self.assertEqual(th.remove_machine("work laptop"), (True, ""))
        made, problem = th.make_join_code(["office-laptop"], PORT, now=NOW)
        self.assertEqual(problem, "")
        self.assertEqual(len(th.machine_list()[0]), 2)
        entries = th.read_hub()[0]["machines"]
        self.assertEqual(entries[:2], before)
        self.assertEqual((entries[2]["pending"], entries[2]["ref"]), (True, made["ref"]))
        self.assertTrue(all("pending" not in e and "ref" not in e for e in entries[:2]))

    def test_pending_entry_rules(self):
        def entry(token, **over):
            e = {"sha256": sha256(token), "label": "", "machine_id": None, "created": tp.utc_iso(NOW)}
            e.update(over)
            return e
        kept = entry("b", pending=True, ref="0a1b2c3d")
        write_hub_file({"machines": [
            entry("a"),                                                    # label "" and no pending
            kept,
            entry("c", pending=True, ref="1a1b2c3d", machine_id="m-x"),    # pending with a bound machine id
            entry("d", pending=True, ref="XYZ"),
            entry("e", pending=True, ref="0A1B2C3D"),
            entry("f", pending=1, ref="2a1b2c3d"),
            entry("g", pending="true", ref="3a1b2c3d")]})
        data, problem = th.read_hub()
        self.assertEqual(problem, "")
        self.assertEqual([e["sha256"] for e in data["machines"]], [kept["sha256"]])
        self.assertIn("entry 1 skipped", log_text())
        self.assertEqual(th.pending_codes(now=NOW)[0],
                         [{"ref": "0a1b2c3d", "label": "", "created": tp.utc_iso(NOW),
                           "valid_until": tp.utc_iso(NOW + 900)}])
        before = state_of(th.hub_path())
        self.assertEqual(th.remove_machine(""), (False, ""))
        self.assertEqual(state_of(th.hub_path()), before)
        write_hub_file({"machines": [kept]})
        self.assertIs(th.hub_mode(), False)
        self.assertEqual(th.set_hub_flag(True), "")
        self.assertIs(th.hub_mode(), True)

    def test_join_code_opens_no_socket_and_docstring(self):
        mocks = patch_sockets(self)
        line = th.make_join_line(["office-laptop"], PORT, TOK43)
        self.assertEqual(th.read_join(line)[1], "")
        made, problem = th.make_join_code(["office-laptop"], PORT, now=NOW)
        self.assertEqual(problem, "")
        self.assertEqual(len(th.pending_codes(now=NOW)[0]), 1)
        self.assertEqual(self.push_as(th.Hub(), made["code"][len(th.JOIN_CODE_PREFIX):], MID, "home desktop", NOW),
                         OK)
        self.assertEqual(th.cancel_join_code(made["ref"]), (False, ""))
        self.assertEqual([m.call_count for m in mocks], [0, 0, 0, 0])
        self.assertIn("join code", th.__doc__)
        self.assertIn("pending", th.__doc__)
