"""Tests for the review-1 fixes: bounded retry of the machine and config writes, a new pairing code replacing an
entry that never pushed, no session rows sent while a page join waits, and the address fallback.
Run: python -m unittest discover -s tests -p "test_review1_fixes.py"
Every test works in a temp TRACKER_HOME (see Home in test_setup_tracker.py); no socket is bound, the real ~/.claude
is never touched."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_setup_tracker as base  # noqa: E402
import test_setup_hub as hubbase  # noqa: E402
import tracker_push as tp  # noqa: E402

tracker = base.tracker
REAL_REPLACE = os.replace


def flaky_replace(fails):
    """An os.replace that raises PermissionError the first `fails` times (None: always), then works."""
    state = {"n": 0}

    def fake(src, dst):
        state["n"] += 1
        if fails is None or state["n"] <= fails:
            raise PermissionError(5, "Access is denied")
        return REAL_REPLACE(src, dst)
    fake.state = state
    return fake


class WriteRetry(base.Home):
    def tmp_files(self):
        return [n for n in self.files() if n.endswith(".tmp")]

    def test_machine_write_retries_once(self):
        self.machine()
        fake = flaky_replace(1)
        with unittest.mock.patch("os.replace", fake), unittest.mock.patch("time.sleep"):
            problem = tracker._write_machine({"id": base.MID, "label": "x", "timezone": "UTC"})
        self.assertEqual(problem, "")
        self.assertEqual(self.read(self.mfile)["label"], "x")
        self.assertEqual(fake.state["n"], 2)
        self.assertEqual(self.tmp_files(), [])

    def test_machine_write_gives_up_after_bounded_tries(self):
        self.machine()
        fake = flaky_replace(None)
        with unittest.mock.patch("os.replace", fake), unittest.mock.patch("time.sleep"):
            problem = tracker._write_machine({"id": base.MID, "label": "y", "timezone": "UTC"})
        self.assertIn("Access is denied", problem)
        self.assertGreater(fake.state["n"], 1)
        self.assertLessEqual(fake.state["n"], 20)
        self.assertEqual(self.read(self.mfile)["label"], "office laptop")
        self.assertEqual(self.tmp_files(), [])

    def test_config_write_retries_once_and_gives_up(self):
        self.config({"a": 1})
        fake = flaky_replace(1)
        with unittest.mock.patch("os.replace", fake), unittest.mock.patch("time.sleep"):
            problem = tracker._write_config(self.cfile, {"a": 2}, True)
        self.assertEqual(problem, "")
        self.assertEqual(self.read(self.cfile), {"a": 2})
        fake = flaky_replace(None)
        with unittest.mock.patch("os.replace", fake), unittest.mock.patch("time.sleep"):
            problem = tracker._write_config(self.cfile, {"a": 3}, True)
        self.assertIn("Access is denied", problem)
        self.assertEqual(self.read(self.cfile), {"a": 2})

    def test_clear_pending_survives_one_refusal(self):
        self.machine(hub_tokens={base.A: base.TJ}, hub_pending={base.A: {"created": base.C1, "expired": False}})
        fake = flaky_replace(1)
        with unittest.mock.patch("os.replace", fake), unittest.mock.patch("time.sleep"):
            problem = tracker.clear_pending(base.A)
        self.assertEqual(problem, "")
        self.assertNotIn("hub_pending", self.read(self.mfile))


class NewCodeReplacesUnpushed(hubbase.Home):
    def test_second_code_replaces_an_entry_that_never_pushed(self):
        th = hubbase.th
        first, tok1 = self.make()
        self.assertEqual(th.accept_code(first, now=hubbase.NOW), ("home desktop", ""))
        second, tok2 = self.make()
        self.assertEqual(th.accept_code(second, now=hubbase.NOW + 5), ("home desktop", ""))
        self.assertEqual(len(self.entries()), 1)
        hub = th.Hub()
        self.assertEqual(self.push(hub, tok1, hubbase.MID)[0], 401)
        self.assertEqual(self.push(hub, tok2, hubbase.MID)[0], 200)

    def test_an_entry_that_pushed_keeps_the_refusal(self):
        th = hubbase.th
        first, tok1 = self.make()
        self.assertEqual(th.accept_code(first, now=hubbase.NOW), ("home desktop", ""))
        self.assertEqual(self.push(th.Hub(), tok1, hubbase.MID)[0], 200)
        second, _ = self.make()
        self.assertEqual(th.accept_code(second, now=hubbase.NOW + 5), (None, hubbase.ON_HUB("home desktop")))
        self.assertEqual(len(self.entries()), 1)


ROWS = [{"id": "s1", "title": "a session"}]
BUILD_ROWS = lambda: ({"format": 1, "machine": {"id": base.MID}, "rows": ROWS}, "f" * 64, "")   # noqa: E731


class WaitingSendsNoRows(base.Home):
    def hub(self, **extra):
        return dict({"url": base.A, "host": "office-laptop", "token": base.TJ}, **extra)

    def tick(self, hub, state, sent, at):
        def send(url, token, body):
            sent.append(body)
            return 200, None, ""
        for th_ in tp.push_once(state, BUILD_ROWS, [hub], clock=lambda: at, send=send):
            th_.join(5)

    def test_hub_list_marks_a_waiting_join_only(self):
        self.machine(hub_tokens={base.A: base.TJ, base.B: base.TB},
                     hub_pending={base.A: {"created": base.C1, "expired": False},
                                  base.B: {"created": base.C1, "expired": True}})
        listed = {h["url"]: h for h in tracker.hub_list({"hubs": [{"url": base.A}, {"url": base.B}]})}
        self.assertIs(listed[base.A].get("waiting"), True)
        self.assertNotIn("waiting", listed[base.B])

    def test_waiting_hub_gets_no_rows_then_rows_after_accept(self):
        state, sent = tp.PushState(), []
        self.tick(self.hub(waiting=True), state, sent, 1000)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["rows"], [])
        self.tick(self.hub(), state, sent, 1030)   # accepted: the waiting mark is gone
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1]["rows"], ROWS)

    def test_digest_copy_matches_snapshot_hash(self):
        import tracker_snapshot as ts
        doc = {"format": 1, "machine": {"id": "m"}, "rows": ROWS, "sent": "x"}
        self.assertEqual(tp._digest(doc), ts.snapshot_hash(doc))

    def test_check_now_waiting_sends_no_rows(self):
        sent = []

        def send(url, token, body):
            sent.append(body)
            return 200, None, ""
        [r] = tp.check_now(tp.PushState(), BUILD_ROWS, [self.hub(waiting=True)], send=send)
        self.assertTrue(r["ok"])
        self.assertEqual(sent[0]["rows"], [])
        tp.check_now(tp.PushState(), BUILD_ROWS, [self.hub()], send=send)
        self.assertEqual(sent[1]["rows"], ROWS)


class AddressFallback(unittest.TestCase):
    @staticmethod
    def fake_socket(own):
        sock = unittest.mock.MagicMock()
        sock.__enter__.return_value = sock
        sock.getsockname.return_value = (own, 51234)
        return sock

    def run_with(self, own):
        web = base.tracker_web
        sock = self.fake_socket(own)
        with unittest.mock.patch.object(web.socket, "gethostname", return_value="office-laptop"), \
                unittest.mock.patch.object(web.socket, "getaddrinfo",
                                           return_value=[(2, 1, 6, "", ("127.0.1.1", 0))]), \
                unittest.mock.patch.object(web.socket, "socket", return_value=sock) as made:
            got = web.hub_addresses()
        return got, sock, made

    def test_fallback_when_only_loopback_is_found(self):
        got, sock, made = self.run_with("192.0.2.77")
        self.assertEqual(got, ("office-laptop", ["192.0.2.77"]))
        sock.connect.assert_called_once_with(("192.0.2.1", 9))
        sock.send.assert_not_called()
        sock.sendto.assert_not_called()

    def test_fallback_skips_loopback(self):
        got, _, _ = self.run_with("127.0.0.1")
        self.assertEqual(got, ("office-laptop", []))


class HalfExpiryHeals(base.Home):
    def waiting(self):
        self.machine(hub_tokens={base.A: base.TJ}, hub_pending={base.A: {"created": base.C1, "expired": False}})

    def test_pending_hub_gone_from_config_is_finished(self):
        self.waiting()
        self.config({"hubs": []})   # the config write of an expiry went through, the machine write did not
        base.tracker_web.pending_upkeep()
        info = self.read(self.mfile)
        self.assertEqual(info.get("hub_tokens", {}), {})
        self.assertEqual(info["hub_pending"], {base.A: {"created": base.C1, "expired": True}})

    def test_configured_hub_and_unreadable_config_are_left_alone(self):
        self.waiting()
        self.config({"hubs": [{"url": base.A}]})
        base.tracker_web.pending_upkeep()
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {base.A: base.TJ})
        os.remove(self.cfile)   # a missing file says nothing about the hubs
        base.tracker_web.pending_upkeep()
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {base.A: base.TJ})
        self.assertIs(self.read(self.mfile)["hub_pending"][base.A]["expired"], False)


class ClearOnlyWhatWasMeant(base.Home):
    def test_a_newer_waiting_join_is_not_cleared(self):
        self.machine(hub_tokens={base.A: base.TB}, hub_pending={base.A: {"created": base.C2, "expired": False}})
        before = self.read(self.mfile)
        self.assertEqual(tracker.clear_pending(base.A, created=base.C1, token=base.TJ), "")
        self.assertEqual(self.read(self.mfile), before)

    def test_the_matching_join_is_cleared_and_the_token_stays(self):
        self.machine(hub_tokens={base.A: base.TJ}, hub_pending={base.A: {"created": base.C1, "expired": False}})
        self.assertEqual(tracker.clear_pending(base.A, created=base.C1, token=base.TJ), "")
        info = self.read(self.mfile)
        self.assertNotIn("hub_pending", info)
        self.assertEqual(info["hub_tokens"], {base.A: base.TJ})

    def test_a_token_that_changed_is_not_cleared(self):
        self.machine(hub_tokens={base.A: base.TB}, hub_pending={base.A: {"created": base.C1, "expired": False}})
        before = self.read(self.mfile)
        self.assertEqual(tracker.clear_pending(base.A, created=base.C1, token=base.TJ), "")
        self.assertEqual(self.read(self.mfile), before)


class FirewallEnabled(base.Home):
    def stub(self, out):
        m = unittest.mock.patch.object(tracker.subprocess, "run", return_value=base.done(0, out))
        mock = m.start()
        self.addCleanup(m.stop)
        return mock

    def test_only_enabled_products_count(self):
        run = self.stub("266240\tOn Guard\r\n262144\tOff Guard\r\n4096\tOther On Guard\r\n0\tZero Guard\r\n")
        self.assertEqual(tracker.firewall_products(), ["On Guard", "Other On Guard"])
        self.assertIn("productState", run.call_args[0][0][-1])

    def test_a_disabled_product_gives_the_windows_rule_line(self):
        self.stub("262144\tOff Guard\r\n")
        self.assertEqual(tracker.firewall_products(), [])
        self.assertEqual(tracker.firewall_line(base.PORT, windows=True), base.FIREWALL_WINDOWS)

    def test_an_enabled_product_is_named(self):
        self.stub("266240\tOn Guard\r\n")
        self.assertEqual(tracker.firewall_line(base.PORT, windows=True), base.PRODUCT_LINE("On Guard"))


class ReadRetry(base.Home):
    def test_read_machine_retries_a_refused_open_once(self):
        self.machine(hub_tokens={base.A: base.TJ})
        real_open, calls = open, []

        def flaky(file, *a, **kw):
            if os.path.basename(str(file)) == os.path.basename(self.mfile) and not calls:
                calls.append(1)
                raise PermissionError(5, "Access is denied")
            return real_open(file, *a, **kw)
        with unittest.mock.patch("builtins.open", flaky), unittest.mock.patch("time.sleep"):
            info, problem = tracker.read_machine()
        self.assertEqual(problem, "")
        self.assertEqual(info["hub_tokens"], {base.A: base.TJ})

    def test_hub_list_reads_the_machine_file_once(self):
        self.machine(hub_tokens={base.A: base.TJ}, hub_pending={base.A: {"created": base.C1, "expired": False}})
        with unittest.mock.patch.object(tracker, "read_machine", wraps=tracker.read_machine) as seen:
            listed = tracker.hub_list({"hubs": [{"url": base.A}]})
        self.assertEqual(seen.call_count, 1)
        self.assertIs(listed[0].get("waiting"), True)


if __name__ == "__main__":
    unittest.main()
