"""Tests for the phase 7 review fixes: a join-code check that the hub takes but does not answer in time counts as still
on its way (D-14), also when the connection drops after it; a second join code never
replaces that token; the /all "WSL" profile chip holds WSL rows only, and Copy resume shows the machine's name (D-09).
Run: python -m unittest discover -s tests -p "test_review_p7_fixes.py"
The join tests use the temp homes of test_web_setup_join.py; every server is on a free 127.0.0.1 port."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.server
import json
import os
import socket
import struct
import sys
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_page_all as page  # noqa: E402
import test_web_setup_join as join  # noqa: E402
import tracker  # noqa: E402
import tracker_hub as th  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_web  # noqa: E402

REAL_CONNECT = socket.create_connection


class StalledHub:
    """A real hub on a free port that refuses an unknown token with 401 (the reachability check) and, for `token`,
    reads the whole request and then does not answer until close()."""

    def __init__(self, token):
        self.got, self.release = [], threading.Event()
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/api/prove":   # as a hub from before proofs answers a sender on the network
                    self.send_response(403)
                    self.send_header("Content-Length", "21")
                    self.end_headers()
                    self.wfile.write(b'{"error":"forbidden"}')
                    return
                if self.headers.get("Authorization") == "Bearer " + token:
                    hub.got.append(json.loads(raw.decode("utf-8")))
                    hub.release.wait(20)
                    return
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


class StalledJoinCheck(join.JoinCase):
    """The real tracker_push.check_now and post(); only the request timeout is shortened."""

    def join_by_code(self, port, token):
        self.patch(tp, "PUSH_EVERY", 60)
        self.recorder()
        self.server()
        return self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], port, token)})

    def test_a_hub_that_takes_the_check_and_stalls_is_a_waiting_join(self):
        token = join.tok()
        hub = StalledHub(token)
        self.addCleanup(hub.close)
        self.patch(tp, "REQUEST_TIMEOUT", 0.5)   # well under SYNC_WAIT: the request times out first, as in real use
        status, answer = self.join_by_code(hub.port, token)
        self.assertEqual(len(hub.got), 1)        # the hub has the push: it may already have accepted the code
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_CODE_SLOW.format(host="127.0.0.1"))
        url = f"http://127.0.0.1:{hub.port}"
        machine = join.read_json(self.machine_file())
        self.assertTrue(machine["hub_tokens"].get(url) == token, "the join's token is not stored")
        self.assertIn(url, machine["hub_pending"])

    def not_sent(self, error):
        """Nothing left this machine: the code is reported as not sent and nothing is stored."""
        def connect(address, *a, **kw):
            if address[1] == 47999:
                raise error
            return REAL_CONNECT(address, *a, **kw)
        self.patch(tp, "probe_hub", lambda url, timeout=None: (True, "reachable"))
        self.patch(socket, "create_connection", connect)
        status, answer = self.join_by_code(47999, join.tok())
        self.assertEqual(status, 400, answer)
        self.assertEqual(answer["message"],
                         tracker_web.SETUP_NOT_SENT.format(line="not reachable"))
        machine = join.read_json(self.machine_file())
        self.assertNotIn("hubs", machine)
        self.assertNotIn("hub_pending", machine)

    def test_a_refused_connection_stores_nothing(self):
        self.not_sent(ConnectionRefusedError(10061, "refused"))

    def test_a_timeout_while_connecting_stores_nothing(self):
        self.not_sent(socket.timeout("timed out"))

    def test_an_unresolved_host_stores_nothing(self):
        self.not_sent(socket.gaierror(11001, "getaddrinfo failed"))


class Hub:
    """A raw hub on a free 127.0.0.1 port: a whole request is read, then the token's entry of `acts` decides. A token
    with no entry is refused with 401 (the reachability check). "stall": no answer until close(); "close": the
    connection is closed with no answer; "reset": it is reset (RST); "ok": 200; a callable: run it, then stall."""

    def __init__(self, acts):
        self.acts, self.release = dict(acts), threading.Event()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(20)
        self.port = self.listener.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                conn = self.listener.accept()[0]
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def serve(self, conn):
        try:
            conn.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(65536)
                if not chunk:
                    return
                data += chunk
            head, body = data.split(b"\r\n\r\n", 1)
            if head.startswith(b"POST /api/prove "):   # as a hub from before proofs answers a sender on the network
                while len(body) < int(head.lower().split(b"content-length:")[1].split(b"\r\n")[0]):
                    body += conn.recv(65536)
                conn.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 21\r\nConnection: close\r\n\r\n'
                             b'{"error":"forbidden"}')
                return
            headers = {}
            for line in head.split(b"\r\n")[1:]:
                name, value = line.split(b":", 1)
                headers[name.strip().lower()] = value.strip()
            while len(body) < int(headers.get(b"content-length", 0)):
                chunk = conn.recv(65536)
                if not chunk:
                    return
                body += chunk
            token = headers.get(b"authorization", b"").decode("ascii").replace("Bearer ", "", 1)
            act = self.acts.get(token, "refuse")
            if callable(act):
                act()
                act = "stall"
            if act == "stall":
                self.release.wait(20)
            elif act == "reset":   # linger 0: close() sends RST, with no FIN before it
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
            elif act in ("ok", "refuse"):
                status = b"200 OK" if act == "ok" else b"401 Unauthorized"
                conn.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass   # a client that gave up (the TLS tests)
        finally:
            conn.close()

    def close(self):
        self.release.set()
        self.listener.close()


class DroppedSend(unittest.TestCase):
    """tracker_push.post() against a real server that takes the request and drops the connection."""

    def setUp(self):   # post() asks the machine file about earlier proofs: never read this computer's own
        p = unittest.mock.patch.object(tracker, "hub_proven", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def send(self, act, scheme="http"):
        token = join.tok()
        hub = Hub({token: act})
        self.addCleanup(hub.close)
        return tp.post(f"{scheme}://127.0.0.1:{hub.port}", token, {"rows": []}, timeout=5)

    def test_a_closed_connection_counts_as_sent(self):
        r = self.send("close")
        self.assertIn("RemoteDisconnected", r[2])
        self.assertTrue(tp.sent_unanswered(r), r)

    def test_a_reset_connection_counts_as_sent(self):
        r = self.send("reset")
        self.assertNotIn("RemoteDisconnected", r[2])   # a reset, not a second kind of close
        self.assertIn("ConnectionResetError", r[2])
        self.assertTrue(tp.sent_unanswered(r), r)

    def test_the_status_and_error_stay_as_before(self):
        """Guard (passes before the fix too): what the automatic push records does not change."""
        for act in ("close", "reset"):
            with self.subTest(act=act):
                self.assertEqual(self.send(act)[:2], (None, "not reachable"))

    def test_a_drop_during_the_tls_handshake_is_not_sent(self):
        """Guard (passes before the fix too): no request left this machine."""
        hub = Hub({})
        self.addCleanup(hub.close)
        hub.serve = lambda conn: (conn.recv(1), conn.close())   # drops the handshake's first bytes
        r = tp.post(f"https://127.0.0.1:{hub.port}", join.tok(), {"rows": []}, timeout=5)
        self.assertEqual(r[:2], (None, "not reachable"))
        self.assertFalse(tp.sent_unanswered(r), r)


class JoinByCodeCase(join.JoinCase):
    """Join by code against Hub: the real check_now and post(), no push thread, a short request timeout."""

    def setUp(self):
        super().setUp()
        self.patch(tp, "PUSH_EVERY", 60)
        self.patch(tp, "REQUEST_TIMEOUT", 0.5)
        self.recorder()
        self.server()

    def hub(self, acts):
        hub = Hub(acts)
        self.addCleanup(hub.close)
        return hub

    def code(self, hub, token):
        return self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], hub.port, token)})

    def stored(self, hub):
        machine = join.read_json(self.machine_file())
        return machine.get("hub_tokens", {}).get(hub.url), machine.get("hub_pending", {}).get(hub.url)


class DroppedJoinCheck(JoinByCodeCase):
    def dropped(self, act):
        token = join.tok()
        hub = self.hub({token: act})
        status, answer = self.code(hub, token)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_CODE_SLOW.format(host="127.0.0.1"))
        stored, pending = self.stored(hub)
        self.assertTrue(stored == token, "the join's token is not stored")
        self.assertIs(pending["join_code"], True)

    def test_a_hub_that_closes_after_the_check_is_a_waiting_join(self):
        self.dropped("close")

    def test_a_hub_that_resets_after_the_check_is_a_waiting_join(self):
        self.dropped("reset")


class SecondJoinCode(JoinByCodeCase):
    def waiting(self, second):
        """(hub, first token, second token, the first join's stored state) with the first code on its way."""
        first, other = join.tok(), join.tok()
        hub = self.hub({first: "stall", other: second})
        status, answer = self.code(hub, first)
        self.assertEqual(status, 200, answer)
        before = self.stored(hub)
        self.assertTrue(before[0] == first and before[1]["join_code"] is True, "no waiting join")
        return hub, first, other, before

    def kept(self, second):
        hub, _, other, before = self.waiting(second)
        time.sleep(1.1)   # "created" is in whole seconds: a second store would show
        status, answer = self.code(hub, other)
        self.assertEqual(status, 400, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_CODE_ON_ITS_WAY.format(host="127.0.0.1"))
        self.assertTrue(self.stored(hub) == before, "the waiting join was changed")

    def test_a_second_code_that_stalls_keeps_the_waiting_token(self):
        self.kept("stall")

    def test_a_second_code_that_is_dropped_keeps_the_waiting_token(self):
        self.kept("close")

    def test_a_second_code_the_hub_answers_connects(self):
        """Guard (passes before the fix too)."""
        hub, _, other, _ = self.waiting("ok")
        status, answer = self.code(hub, other)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_JOINED.format(host="127.0.0.1", every=tp.PUSH_EVERY))
        stored, pending = self.stored(hub)
        self.assertTrue(stored == other, "the accepted token is not stored")
        self.assertIsNone(pending)

    def test_a_second_code_the_hub_refuses_changes_nothing(self):
        """Guard (passes before the fix too)."""
        hub, _, other, before = self.waiting("refuse")
        status, answer = self.code(hub, other)
        self.assertEqual(status, 400, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_CODE_REFUSED.format(
            host="127.0.0.1", line="token refused (HTTP 401)"))
        self.assertTrue(self.stored(hub) == before, "the waiting join was changed")

    def test_a_first_code_accepted_during_the_second_check_keeps_its_token(self):
        """The push thread can get the first token accepted while the second code's check is still out."""
        hub, first, other, _ = self.waiting("stall")
        hub.acts[other] = lambda: tracker.clear_pending(hub.url)
        status, answer = self.code(hub, other)
        self.assertEqual(status, 400, answer)
        self.assertEqual(answer["message"], tracker_web.SETUP_ALREADY_SENDING.format(host="127.0.0.1"))
        stored, pending = self.stored(hub)
        self.assertTrue(stored == first, "the accepted token was replaced")
        self.assertIsNone(pending)

    def test_a_code_that_can_no_longer_be_accepted_is_replaced(self):
        """Guard (passes before the fix too): only a code still on its way is kept."""
        hub, _, other, _ = self.waiting("stall")
        machine = join.read_json(self.machine_file())
        machine["hub_pending"][hub.url]["created"] -= th.PAIR_CODE_TTL + th.PAIR_CODE_FUTURE + 1
        join.write_json(self.machine_file(), machine)
        status, answer = self.code(hub, other)
        self.assertEqual(status, 200, answer)
        self.assertTrue(self.stored(hub)[0] == other, "the new token is not stored")


@unittest.skipUnless(page.NODE, "node not installed")
class WslProfileChip(unittest.TestCase):
    def test_a_single_profile_machine_is_not_counted_as_wsl(self):
        r = page.run2("""give([own("home desktop", [row("a", { profile: "work" }), row("b", { profile: "personal" }),
              row("w", { profile: "", host: "wsl" })]), block("m2", "office laptop", [row("c", { profile: "" })])]);
            await load(); const out = [chipTexts("profiles")];
            tick("profiles", "WSL"); out.push(names()); tick("profiles", "WSL"); tick("profiles", "No profile");
            out.push(names()); return out""")
        self.assertEqual(r, [["All4", "personal1", "work1", "WSL1", "No profile1"], ["session w"], ["session c"]])


@unittest.skipUnless(page.NODE, "node not installed")
class CopyResumeName(unittest.TestCase):
    def test_the_button_starts_with_the_machine_and_is_titled_copy_resume(self):
        r = page.run2("""give([own("home desktop", [row("a")])]); await load();
          const b = buttons(cell(lines()[0], "copy"))[0];
          return [b.textContent, b.title, b.getAttribute("aria-label")]""")
        self.assertEqual(r, ["\u29c9 home desktop", "Copy resume (home desktop): claude --resume a",
                             "Copy resume (home desktop)"])


class CopyResumeRoom(page.CssCase):
    def test_home_desktop_fits_the_narrowest_copy_column(self):
        """The label "\u29c9 home desktop" measures 92 px in Segoe UI 12 px (headless Chrome)."""
        pad = sum(page.sides(page.rule_for(self.rules, ".cpb").get("padding", "4px 10px")))
        for w in page.widths(self.rules):
            with self.subTest(width=w):
                cells = [c for c in page.CELLS if page.cascade(self.rules, (c,), "display", w) != "none"]
                mins = page.tracks(page.cascade(self.rules, ("line",), "grid-template-columns", w))
                self.assertGreaterEqual(mins[cells.index("copy")] - pad - 2, 92)


if __name__ == "__main__":
    unittest.main()
