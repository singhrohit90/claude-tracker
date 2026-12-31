"""The hub proves it holds the pairing before a sender puts its token or sessions on the wire.
Run: python -m unittest discover -s tests -p "test_hub_proof.py"

The hub is a second process (a real tracker_web.Server in hub mode on 127.0.0.1, told that its clients are network
clients); this process is the sender. Fake hubs record every byte they receive. Every file is in a temp folder; no
test binds 0.0.0.0, uses the default port or reads the real ~/.claude.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_web  # noqa: E402

SECRET_ROW = "secret-session-name"
DOC = {"format": 1, "machine": {"id": "sender-machine-id", "label": "sender"},
       "rows": [{"kind": "session", "id": "s1", "name": SECRET_ROW}]}
OLD_TOKEN = "O" * 43     # a token from before proofs
OLD_ANSWER = (403, {"error": "forbidden"})   # what an older hub answers to POST /api/prove from the network

HUB_PROCESS = r"""
import json, sys, threading
sys.path.insert(0, sys.argv[1])
import tracker_hub as th, tracker_web
tracker_web.Handler._client_ip = lambda handler: "192.0.2.10"
tracker_web.HUB_ON = True
srv = tracker_web.Server(("127.0.0.1", 0), tracker_web.Handler)
tracker_web.PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
print(json.dumps({"port": tracker_web.PORT}), flush=True)
for line in sys.stdin:
    what, arg = json.loads(line)
    if what == "add":
        out = th.add_machine(arg)[0]
    elif what == "code":
        out = th.make_join_code(["127.0.0.1"], int(arg))[0]
    elif what == "accept":
        out = th.accept_code(arg)
    print(json.dumps(out), flush=True)
"""


class HubProcess:
    def __init__(self, home):
        env = dict(os.environ, TRACKER_HOME=home, HOME=home, USERPROFILE=home)
        self.p = subprocess.Popen([sys.executable, "-c", HUB_PROCESS, ROOT], env=env, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.port = json.loads(self.p.stdout.readline())["port"]
        self.url = f"http://127.0.0.1:{self.port}"

    def ask(self, what, arg):
        self.p.stdin.write(json.dumps([what, arg]) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def close(self):
        self.p.kill()
        self.p.communicate()


class FakeHub:
    """Answers POST /api/prove with prove(body) -> (status, answer) and anything else with 200; keeps every byte."""

    def __init__(self, prove, push=200, keep_alive=True):
        """keep_alive False: the answers are HTTP/1.0, so the connection closes after each one."""
        self.seen = []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if keep_alive else "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.seen.append((self.path, str(self.headers), body))
                status, answer = prove(json.loads(body)) if self.path == "/api/prove" else (push, {"ok": True})
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def wire(self):
        return "".join(path + headers + body.decode("utf-8", "replace") for path, headers, body in self.seen)


class ProofCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tracker-proof-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "sender")
        self.hub_home = os.path.join(self.tmp, "hub")
        os.makedirs(self.home)
        os.makedirs(self.hub_home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.home,
                                                    "USERPROFILE": self.home})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("TRACKER_BACKUP", None)
        self.assertTrue(tracker.machine_path().startswith(self.tmp))
        tracker.ensure_machine()

    def hub(self):
        h = HubProcess(self.hub_home)
        self.addCleanup(h.close)
        return h

    def fake(self, prove=lambda body: OLD_ANSWER, **kw):
        f = FakeHub(prove, **kw)
        self.addCleanup(f.close)
        return f

    def push(self, url, token, waiting=False):
        """One Check connection to url: a full push, as a new server run would make."""
        hubs = [{"url": url, "host": "127.0.0.1", "token": token, "waiting": waiting}]
        doc = dict(DOC, machine={"id": tracker.read_machine()[0]["id"], "label": "sender"})   # as a pairing code names it
        [r] = tp.check_now(tp.PushState(), lambda: (doc, "digest", ""), hubs)
        return r

    def assertNothingLeaked(self, fake, token):
        wire = fake.wire()
        self.assertTrue(fake.seen)
        self.assertEqual({path for path, _, _ in fake.seen}, {"/api/prove"})
        for secret in (token, hashlib.sha256(token.encode()).hexdigest(), SECRET_ROW, "Authorization"):
            self.assertNotIn(secret, wire)


class RealHub(ProofCase):
    def test_1_the_real_hub_is_connected_with_no_new_code(self):
        hub = self.hub()
        token = hub.ask("add", "sender")
        r = self.push(hub.url, token)
        self.assertEqual((r["ok"], r["line"]), (True, tp.CHECK_OK))

    def test_1_a_pairing_from_before_the_update_is_connected(self):
        with open(os.path.join(self.hub_home, "tracker-hub.json"), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "machines": [{"sha256": hashlib.sha256(OLD_TOKEN.encode()).hexdigest(),
                                                  "label": "sender", "machine_id": None,
                                                  "created": "2026-12-01T00:00:00+00:00"}]}, f)
        hub = self.hub()
        with unittest.mock.patch.object(tp, "_send_bearer", side_effect=AssertionError("sent without proof")):
            r = self.push(hub.url, OLD_TOKEN)
        self.assertEqual((r["ok"], r["line"]), (True, tp.CHECK_OK))

    def test_6_the_same_hub_at_a_new_address_still_proves_itself(self):
        first = self.hub()
        token = first.ask("add", "sender")
        self.assertTrue(self.push(first.url, token)["ok"])
        first.close()
        second = self.hub()   # same hub files, another port
        self.assertNotEqual(second.url, first.url)
        self.assertTrue(self.push(second.url, token)["ok"])
        self.assertTrue(self.push(f"http://localhost:{second.port}", token)["ok"])

    def test_each_send_asks_with_a_fresh_nonce(self):
        fake = self.fake(lambda body: (401, {"error": "token"}))
        self.push(fake.url, tp.PROOF_TOKEN + "a" * 43)
        self.push(fake.url, tp.PROOF_TOKEN + "a" * 43)
        nonces = [json.loads(body)["nonce"] for _, _, body in fake.seen]
        self.assertEqual(len(set(nonces)), 2)

    def test_proof_and_push_share_one_connection(self):
        hub = self.hub()
        token = hub.ask("add", "sender")
        with unittest.mock.patch.object(tp.http.client.HTTPConnection, "connect", autospec=True,
                                        side_effect=tp.http.client.HTTPConnection.connect) as connect:
            self.assertTrue(self.push(hub.url, token)["ok"])
        self.assertEqual(connect.call_count, 1)


class WrongHub(ProofCase):
    """Behaviour 2: something else answers at the hub's address."""

    def paired(self):
        """A token of the real hub, which has proved itself to this sender once."""
        hub = self.hub()
        with open(os.path.join(self.hub_home, "tracker-hub.json"), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "machines": [{"sha256": hashlib.sha256(OLD_TOKEN.encode()).hexdigest(),
                                                  "label": "sender", "machine_id": None,
                                                  "created": "2026-12-01T00:00:00+00:00"}]}, f)
        self.assertTrue(self.push(hub.url, OLD_TOKEN)["ok"])
        return hub

    def refused(self, prove, token, line):
        fake = self.fake(prove)
        r = self.push(fake.url, token)
        self.assertEqual((r["ok"], r["line"]), (False, line))
        self.assertNothingLeaked(fake, token)

    def test_2_a_wrong_proof_gets_no_token_and_no_sessions(self):
        self.refused(lambda body: (200, {"proof": "0" * 64}), OLD_TOKEN, tp.NOT_HUB)

    def test_2_a_server_that_answers_200_to_everything_gets_nothing(self):
        self.refused(lambda body: (200, {"ok": True}), OLD_TOKEN, tp.NOT_HUB)

    def test_2_an_echo_of_the_senders_own_tag_is_not_a_proof(self):
        self.refused(lambda body: (200, {"proof": body["tag"]}), OLD_TOKEN, tp.NOT_HUB)

    def test_2_a_recorded_proof_replayed_is_not_a_proof(self):
        old = tp.hub_proof(tp.proof_key(OLD_TOKEN), "1" * 64)
        self.refused(lambda body: (200, {"proof": old}), OLD_TOKEN, tp.NOT_HUB)

    def test_2_another_tracker_hub_gets_nothing(self):
        self.refused(lambda body: (401, {"error": "token"}), OLD_TOKEN, tp.UNKNOWN_HUB)

    def test_2_an_error_status_is_named_and_nothing_is_sent(self):
        unproved = tp.PROOF_TOKEN + "b" * 43
        answers = ((500, {"error": "error, see tracker.log"}), (502, "Bad Gateway"), (404, {}),
                   (403, {"error": "host"}))
        for token in (OLD_TOKEN, unproved):
            for status, body in answers:
                self.refused(lambda _, a=(status, body): a, token, f"HTTP {status}")
        self.paired()
        for status, body in answers:
            self.refused(lambda _, a=(status, body): a, OLD_TOKEN, f"HTTP {status}")

    def test_2_an_odd_status_that_is_no_error_is_not_your_hub(self):
        for status in (204, 302):
            self.refused(lambda _, s=status: (s, {}), OLD_TOKEN, tp.NOT_HUB)

    def test_2_the_page_server_says_it_on_the_hub_line(self):
        fake = self.fake(lambda body: (200, {"proof": "0" * 64}))
        state = tp.PushState()
        hubs = [{"url": fake.url, "host": "127.0.0.1", "token": OLD_TOKEN}]
        for th in tp.push_once(state, lambda: (DOC, "digest", ""), hubs):
            th.join(10)
        self.assertEqual(tp.hub_status(state, hubs)[0]["error"], tp.NOT_HUB)

    def test_5_after_one_proof_an_answer_without_proof_is_refused(self):
        self.paired()
        self.refused(lambda body: OLD_ANSWER, OLD_TOKEN, tp.NO_PROOF)

    def test_5_the_proof_is_remembered_in_the_machine_file_without_the_token(self):
        self.paired()
        with open(tracker.machine_path(), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(len(json.loads(text)["hub_proven"]), 1)
        self.assertNotIn(hashlib.sha256(OLD_TOKEN.encode()).hexdigest(), text)

    def test_5_a_downgraded_hub_is_accepted_again_after_a_new_join(self):
        self.paired()
        old_hub = self.fake()
        self.assertTrue(self.push(old_hub.url, "N" * 43)["ok"])   # the older hub's new join: a new token


class MixedVersions(ProofCase):
    def test_4_a_new_sender_still_reaches_an_older_hub(self):
        old_hub = self.fake()
        r = self.push(old_hub.url, OLD_TOKEN)
        self.assertEqual((r["ok"], r["line"]), (True, tp.CHECK_OK))
        self.assertEqual([p for p, _, _ in old_hub.seen], ["/api/prove", "/api/push"])

    def test_4_an_older_sender_still_reaches_a_new_hub(self):
        hub = self.hub()
        token = hub.ask("add", "sender")
        data = dict(DOC, sent="2026-12-25T00:00:00+00:00")   # plain Bearer, as an older sender sends
        self.assertEqual(tp.post(hub.url, token, data, 10, prove=False)[0], 200)

    def test_a_token_of_a_proving_hub_is_never_sent_without_a_proof(self):
        token = tp.PROOF_TOKEN + "a" * 43   # never proved here: a new join, or `hub --add`
        fake = self.fake()                  # mimics an older hub
        r = self.push(fake.url, token)
        self.assertEqual((r["ok"], r["line"]), (False, tp.NO_PROOF))
        self.assertNothingLeaked(fake, token)


class ClosedAfterTheProof(ProofCase):
    """The proof answer closes the connection, as a proxy without keep-alive does."""

    def proxy(self):
        def prove(body):
            return 200, {"proof": tp.hub_proof(tp.proof_key(OLD_TOKEN), body["nonce"])}
        return self.fake(prove, keep_alive=False)

    def test_http_sends_nothing_and_says_why(self):
        fake = self.proxy()
        r = self.push(fake.url, OLD_TOKEN)
        self.assertEqual((r["ok"], r["line"]), (False, tp.CLOSED))
        self.assertNothingLeaked(fake, OLD_TOKEN)

    def certificates(self, *certs):
        """_identity as for TLS: the first connection shows certs[0], the second certs[1]."""
        shown = list(certs)
        return unittest.mock.patch.object(tp, "_identity",
                                          lambda conn: (conn.sock.getpeername()[:2], shown.pop(0)))

    def test_tls_with_the_same_certificate_sends_to_the_same_address(self):
        fake = self.proxy()
        with self.certificates(b"hub", b"hub"), \
                unittest.mock.patch.object(tp.socket, "create_connection",
                                           wraps=tp.socket.create_connection) as connect:
            r = self.push(fake.url, OLD_TOKEN)
        self.assertEqual((r["ok"], r["line"]), (True, tp.CHECK_OK))
        self.assertEqual(connect.call_args_list[-1][0][0], ("127.0.0.1", fake.srv.server_address[1]))

    def test_tls_with_another_certificate_sends_nothing(self):
        fake = self.proxy()
        with self.certificates(b"hub", b"someone else"):
            r = self.push(fake.url, OLD_TOKEN)
        self.assertEqual((r["ok"], r["line"]), (False, tp.CLOSED))
        self.assertNothingLeaked(fake, OLD_TOKEN)


class UnreadableMachineFile(ProofCase):
    def proven_once(self):
        self.assertTrue(self.push(self.fake(lambda body: (200, {"proof": tp.hub_proof(tp.proof_key(OLD_TOKEN),
                                                                                     body["nonce"])})).url,
                                  OLD_TOKEN)["ok"])

    def post_to_an_old_answer(self):
        """The file is damaged, then an answerer that looks like an older hub gets a send."""
        fake = self.fake()
        with open(tracker.machine_path(), "w", encoding="utf-8") as f:
            f.write("{half a file")
        return fake, tp.post(fake.url, OLD_TOKEN, DOC)

    def test_not_knowing_is_not_never(self):
        self.proven_once()
        tp._proven.clear()   # as a new run of the tracker
        tp._saved.clear()
        fake, r = self.post_to_an_old_answer()
        self.assertEqual(r, (None, tp.NO_MARK, ""))
        self.assertNothingLeaked(fake, OLD_TOKEN)

    def test_a_proof_seen_by_this_run_is_kept_in_memory(self):
        self.proven_once()
        fake, r = self.post_to_an_old_answer()
        self.assertEqual(r, (None, tp.NO_PROOF, ""))
        self.assertNothingLeaked(fake, OLD_TOKEN)


class Joining(ProofCase):
    """Behaviour 3, through this machine's page server."""

    def setUp(self):
        super().setUp()
        self.srv = tracker_web.Server(("127.0.0.1", 0), tracker_web.Handler)
        self.port = self.srv.server_address[1]
        # no push thread: it would outlive this test's temp home
        for name, value in (("PORT", self.port), ("HUB_ON", False), ("PUSH", tp.PushState()),
                            ("start_push", lambda: True)):
            p = unittest.mock.patch.object(tracker_web, name, value)
            p.start()
            self.addCleanup(p.stop)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def join(self, address, code=""):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/hub/join",
                                     json.dumps({"address": address, "code": code}).encode(),
                                     {"X-Tracker-Token": tracker_web.TOKEN})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=60) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_3_the_hub_that_made_the_code_is_accepted(self):
        hub = self.hub()
        made = hub.ask("code", hub.port)
        status, answer = self.join(made["line"])
        self.assertEqual(status, 200, answer)
        self.assertEqual(tracker.hub_tokens()[hub.url], made["code"][len("ctjoin-"):])

    def test_3_any_other_hub_gets_no_code(self):
        hub = self.hub()
        made = hub.ask("code", hub.port)
        token = made["code"][len("ctjoin-"):]
        for prove in (lambda b: OLD_ANSWER, lambda b: (200, {"proof": "0" * 64}), lambda b: (401, {"error": "token"})):
            fake = self.fake(lambda b, p=prove: p(b))
            # the probe's push of {} carries a throwaway token; an older hub refuses it with 401
            with unittest.mock.patch.object(tp, "probe_hub", return_value=(True, "reachable")):
                status, answer = self.join(fake.url, made["code"])
            self.assertEqual(status, 400, answer)
            self.assertNothingLeaked(fake, token)
            self.assertEqual(tracker.hub_tokens(), {})

    def test_join_hub_stores_nothing_when_the_check_fails(self):
        for prove in ((503, {"error": "hub stopping"}), (200, {"ok": True}), (500, {})):
            fake = self.fake(lambda body, answer=prove: answer, push=401)   # 401: answers like a hub
            status, answer = self.join(fake.url)
            self.assertEqual((status, answer["message"]),
                             (400, tracker_web.SETUP_CHECK_FAILED.format(host="127.0.0.1")))
            self.assertEqual(tracker.hub_tokens(), {})

    def test_the_addresses_of_a_line_are_proved_at_the_same_time(self):
        def proves(url, token, timeout=None):
            time.sleep(1.0)
            return url.endswith(":2")
        urls = ["http://127.0.0.1:1", "http://127.0.0.1:2"]
        with unittest.mock.patch.object(tp, "probe_hub", return_value=(True, "reachable")), \
                unittest.mock.patch.object(tp, "hub_proves", proves):
            start = time.monotonic()
            got = tracker_web.Handler._probe_all(urls, OLD_TOKEN)
        self.assertLess(time.monotonic() - start, 1.8)
        self.assertEqual(got, (urls[1], "reachable"))

    def test_a_slow_real_hub_is_not_passed_over_for_a_fast_other_tracker(self):
        fast, slow = "http://127.0.0.1:1", "http://127.0.0.1:2"

        def probe(url, timeout=None):
            time.sleep(0.2 if url == slow else 0)
            return True, "reachable"

        def proves(url, token, timeout=None):
            time.sleep(1.5 if url == slow else 0)
            return url == slow
        with unittest.mock.patch.object(tp, "PROBE_TIMEOUT", 0.3), \
                unittest.mock.patch.object(tp, "probe_hub", probe), \
                unittest.mock.patch.object(tp, "hub_proves", proves):
            got = tracker_web.Handler._probe_all([fast, slow], OLD_TOKEN)
        self.assertEqual(got, (slow, "reachable"))

    def test_join_hub_pairing_sends_nothing_until_the_hub_accepted(self):
        hub = self.hub()
        status, answer = self.join(f"127.0.0.1:{hub.port}")
        self.assertEqual(status, 200, answer)
        token = tracker.hub_tokens()[hub.url]
        self.assertTrue(token.startswith(tp.PROOF_TOKEN))
        r = self.push(hub.url, token, waiting=True)
        self.assertEqual((r["ok"], r["line"]), (False, tp.UNKNOWN_HUB))
        self.assertEqual(hub.ask("accept", answer["code"])[1], "")
        self.assertTrue(self.push(hub.url, token, waiting=True)["ok"])


class Docs(unittest.TestCase):
    def test_the_promise_about_other_answerers_names_its_exception(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            text = " ".join(f.read().split())
        promise = text[text.index("Anything else answering there gets neither"):][:300]
        self.assertIn("one exception is a token made before this version that your hub has not proved yet", promise)


if __name__ == "__main__":
    unittest.main()
