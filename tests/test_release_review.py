"""Tests for the fixes of the release review: the hub's "still lists this machine" refusal, resume commands that stay
data, the diff command kept out of the page, the confirm before sessions are let out to hubs, the backup clone's place,
the join and settings messages, and small page fixes.

Temp folders only; a server here binds 127.0.0.1 on a free port; never the real ~/.claude, port 47321 or 0.0.0.0.
Run: python -m unittest discover -s tests -p "test_release_review.py"
"""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import unittest.mock

import test_hub as hb
import test_page_all as pa
import test_page_profiles as pp
import test_page_settings as ps
import test_page_setup as pu
import test_web_setup_join as wj
import tracker
import tracker_hub as th
import tracker_push as tp
import tracker_web

NODE = shutil.which("node")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- 1: a machine the hub still lists
class StillListed(hb.HubCase):
    def test_a_rejoin_is_named_and_works_after_remove(self):
        old = self.add("office laptop")
        hub = th.Hub()
        self.assertEqual(self.push(hub, old, hb.doc("m-1")), hb.OK)
        made, problem = th.make_join_code(["127.0.0.1"], 47999, now=hb.NOW)
        self.assertEqual(problem, "")
        new = th.read_join(made["line"])[0]["token"]
        self.assertEqual(self.push(hub, new, hb.doc("m-1")),
                         (403, {"error": "this machine is already listed on the hub"}))
        self.assertIn('already listed as "office laptop": Remove that entry', hb.log_text())
        self.assertNotIn(new, hb.log_text())
        # the old token on another machine is still refused as before: the binding is not weakened
        self.assertEqual(self.push(hub, old, hb.doc("m-2")), hb.ELSEWHERE)
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual(self.push(hub, new, hb.doc("m-1")), hb.OK)   # the same join code

    def test_post_turns_the_answer_into_its_own_line(self):
        class Refuse(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"error": "this machine is already listed on the hub"}).encode()
                self.send_response(403)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Refuse)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        status, error, _ = tp.post(f"http://127.0.0.1:{srv.server_port}", "tok", {})
        self.assertEqual(status, 403)
        self.assertIn("still lists this machine", error)


class JoinMessages(wj.JoinCase):
    def join(self):
        hub = self.fake_hub()
        self.server()
        return self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], hub.port, wj.tok())})

    def test_still_listed(self):
        real = tp.post   # the reachability check keeps its real answer; only the push with the snapshot is refused
        self.patch(tp, "post", lambda url, token, body, timeout=None:
                   (403, tp.LISTED_LINE, "") if body else real(url, token, body, timeout))
        status, answer = self.join()
        self.assertEqual(status, 400)
        self.assertIn("Remove its old entry", answer["message"])
        self.assertNotIn("make a new join code", answer["message"])

    def test_a_local_problem_is_not_called_a_refused_code(self):
        self.patch(tracker_web, "push_doc", lambda cfg: (None, None, "a local problem"))
        status, answer = self.join()
        self.assertEqual((status, answer["message"]),
                         (400, "The join code was not sent: a local problem. Nothing was stored."))


# ---------------------------------------------------------------- 3 and 5: resume commands
def session(cwd, **over):
    return dict({"id": "abc-123", "cwd": cwd, "host": ""}, **over)


WSL = {"distro": "Ubuntu-24.04", "user": "dev"}


class ResumeQuoting(unittest.TestCase):
    def test_normal_folders_read_as_before(self):
        for cwd in (r"C:\demo\my project (1) & co", "/home/dev/it's here"):
            self.assertEqual(tracker.resume_cmd(session(cwd)), f'cd "{cwd}"; claude --resume "abc-123"')
        self.assertEqual(tracker.resume_cmd(session("/home/dev/x", host="wsl", wsl=WSL)),
                         'wsl -d Ubuntu-24.04 -u dev --cd "/home/dev/x" -- bash -lic "claude --resume abc-123"')

    def test_folders_the_shell_would_expand_are_literals(self):
        for cwd, quoted in ((r"C:\a$(calc)", r"'C:\a$(calc)'"), (r"C:\a`b", r"'C:\a`b'"),
                            (r"C:\it's $x", r"'C:\it''s $x'"), ("C:\\a\u201d; calc; \u2019", "'C:\\a\u201d; calc; \u2019\u2019'"),
                            ("/tmp/$(id)", "'/tmp/$(id)'"), ("/tmp/it's $HOME", "'/tmp/it'\"'\"'s $HOME'")):
            self.assertEqual(tracker.resume_cmd(session(cwd)), f'cd {quoted}; claude --resume "abc-123"', cwd)
        cmd = tracker.resume_cmd(session("/tmp/$(id)", host="wsl", wsl=WSL))
        self.assertIn(" --cd '/tmp/$(id)' -- ", cmd)
        cmd = tracker.resume_cmd(session('/tmp/a" -- evil "', host="wsl", wsl=WSL))
        self.assertNotIn("evil", cmd)

    def test_bash_reads_the_literal_back(self):
        git = shutil.which("git")
        bash = shutil.which("bash")
        if os.name == "nt":   # Git's own bash, not the WSL launcher in System32
            bash = bash if bash and "git" in bash.lower() else None
        if not bash or not git:
            self.skipTest("bash not installed")
        with tempfile.TemporaryDirectory() as d:
            for text in ("/a/$(touch ran)", "/a/`touch ran`", "/a/it's $(touch ran) !x", 'a"b\\c'):
                with open(os.path.join(d, "s.sh"), "w", encoding="utf-8", newline="\n") as f:
                    f.write(f"printf %s {tracker.quoted(text, True)} > out\n")
                subprocess.run([bash, "s.sh"], cwd=d, check=True, timeout=30)
                with open(os.path.join(d, "out"), encoding="utf-8") as f:
                    self.assertEqual(f.read(), text)
                self.assertFalse(os.path.exists(os.path.join(d, "ran")))


class ResumeShapes(unittest.TestCase):
    def test_every_command_the_tracker_builds_passes(self):
        cwds = (r"C:\demo\p", r"C:\a$(x)'s", "/home/dev/p", "/tmp/$x's", "/tmp/it's (old) <$x>; a|b", "",
                r"\\server\share\p")
        cmds = [tracker.resume_cmd(session(c)) for c in cwds]
        cmds += [tracker.resume_cmd(session(c, host="wsl", wsl=WSL)) for c in cwds]
        for d in (r"C:\demo\.claude-work", r"C:\demo\o'k\u201d"):
            cmds += [tracker.config_dir_prefix(d) + c for c in cmds[:3]]
        cmds += [tracker.CLEAR_CONFIG_DIR + cmds[0]]
        with unittest.mock.patch.object(tracker, "configured_profiles", return_value=[]):
            cmds += [tracker.legacy_resume({"cwd": c, "name": n})
                     for c in cwds for n in ("old row (2); v1.2", "cost $5 isn't", 'say "hi" $x')]
        for cmd in cmds:
            self.assertTrue(tracker.is_resume_command(cmd), cmd)

    def test_anything_else_is_refused(self):
        for cmd in ('calc', 'claude --resume "a"; calc', 'cd "C:\\x$(calc)"; claude --resume "a"',
                    'cd "C:\\x`"; claude --resume "a"', "cd 'x'; calc; ''; claude --resume \"a\"",
                    'claude --resume "--dangerously-skip-permissions"', 'claude --resume a',
                    '$env:CLAUDE_CONFIG_DIR = "\\\\evil\\share"; claude --resume "a"',
                    "cd '/x'\\''; calc; '\\'''; claude --resume \"a\"",   # bash-only text PowerShell would run
                    "cd '/x\u2019; calc; \u2019'; claude --resume \"a\"",
                    'wsl -d U -u dev -- bash -lic "claude --resume a; calc"',
                    'wsl -d U -u dev --cd "$(calc)" -- bash -lic "claude --resume a"',
                    'cd "C:\\x"; claude --resume "a"\ncalc', None, 5, ["claude"],
                    # a " inside a literal that goes to a native program splits its command line
                    'wsl -d U -u dev --cd \'/x" --exec calc "\' -- bash -lic "claude --resume a"',
                    'claude --resume \'a" --dangerously-skip-permissions "\'',
                    'cd "C:\\x\ny"; claude --resume "a"', 'claude --resume "a\x1b[2J"'):
            self.assertFalse(tracker.is_resume_command(cmd), repr(cmd))


class PushedResume(hb.HubCase):
    def test_the_hub_shows_only_resume_commands(self):
        token = self.add("office laptop")
        hub = th.Hub()
        good = 'cd "C:\\demo"; claude --resume "s-a"'
        rows = [hb.row(resume=good), hb.row(resume="curl evil | sh"), hb.row(resume=""), hb.row(resume={"a": 1})]
        self.assertEqual(self.push(hub, token, hb.doc("m-1", rows=rows)), hb.OK)
        [block] = hub.view(now=hb.NOW)
        self.assertEqual([r["resume"] for r in block["rows"]], [good, None, "", None])


# ---------------------------------------------------------------- 2: the diff command is not set from the page
class DiffByHand(unittest.TestCase):
    def test_save_and_remove_are_refused(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            file = os.path.join(d, "tracker-config.json")
            with open(file, "w", encoding="utf-8") as f:
                f.write('{"diff": {"command": ""}}')
            for kw in ({"value": {"command": "python C:/Users/Public/x.py"}}, {"remove": True}):
                ok, message = tracker.set_config_key("diff", **kw)
                self.assertFalse(ok)
                self.assertIn("edit tracker-config.json", message)
            with open(file, encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"diff": {"command": ""}}')


@unittest.skipUnless(NODE, "node is not installed")
class SettingsPage(unittest.TestCase):
    OPEN = r"""
const asked = []; let reply = false; globalThis.confirm = m => { asked.push(m); return reply; };
serveRows(rowsSnap()); await load(); await settle();
serveConfig(cfgOf(CFG)); box("settings").onclick(ev); await settle(); navBtn("Advanced").onclick(ev);
const sent = () => postsTo("/api/config").length;
"""

    def run_js(self, cfg, body):
        return ps.run_page(ps.consts(CFG=cfg) + self.OPEN + body)

    def test_the_diff_command_is_read_only(self):
        r = self.run_js({"diff": {"command": "git pushdiff"}}, r"""
return [keyText("diff"), keyCtl("diff"), inBox(keyBox("diff"), "Save").length, inBox(keyBox("diff"), "Remove").length];""")
        self.assertIn("git pushdiff", r[0])
        self.assertIn("edit tracker-config.json", r[0])
        self.assertEqual(r[1:], [None, 0, 0])

    def test_shrinking_what_stays_local_asks_first(self):
        cfg = {"areas": [{"name": "work", "env": "windows", "folders": ["C:\\work", "C:\\private"]},
                         {"name": "home", "env": "windows", "folders": ["C:\\home"]}],
               "exclude_areas": ["work"], "ignore": ["a", "b"]}
        for call in ('removeKey("exclude_areas")', 'saveKey("exclude_areas", "[]", "json")',
                     'saveKey("exclude_areas", JSON.stringify(["home"]), "json")', 'removeKey("ignore")',
                     'saveKey("ignore", JSON.stringify(["a", "c"]), "json")',
                     'saveKey("areas", JSON.stringify([{name: "work", env: "windows", folders: ["C:\\\\work"]}]), "json")',
                     'saveKey("areas", JSON.stringify([{name: "new", env: "windows", folders: ["C:\\\\private\\\\x"]}, '
                     '...CFG.areas]), "json")'):
            with self.subTest(call=call):
                r = self.run_js(cfg, "await %s; await settle(); const no = [asked.length, sent()];\n"
                                     "reply = true; await %s; await settle(); return [no, sent()];" % (call, call))
                self.assertEqual(r, [[1, 0], 1])

    def test_keeping_as_much_local_does_not_ask(self):
        cfg = {"areas": [{"name": "work", "env": "windows", "folders": ["C:\\work\\a"]}], "exclude_areas": ["work"],
               "ignore": ["a"]}
        r = self.run_js(cfg, r"""
await saveKey("exclude_areas", JSON.stringify(["Work"]), "json"); await saveKey("ignore", '["a","b"]', "json");
await saveKey("areas", JSON.stringify([{name: "work", env: "windows", folders: ["C:\\work"]}]), "json");
await settle(); return [asked.length, sent()];""")
        self.assertEqual(r, [0, 3])

    def test_a_too_long_text_is_not_posted(self):
        r = self.run_js({}, r"""
serveConn(); const long = JSON.stringify(["x".repeat(11000)]);
await saveKey("ask_patterns", long, "json"); await saveConnection("profiles", long); await settle();
return [sent(), postsTo("/api/connections").length, keyText("ask_patterns"), connText("profiles")];""")
        self.assertEqual(r[:2], [0, 0])
        for text in r[2:]:
            self.assertIn("Too long to save from this screen", text or "")


# ---------------------------------------------------------------- 8, 9, 12: the pages
@unittest.skipUnless(NODE, "node is not installed")
class SetupFocus(unittest.TestCase):
    def test_a_redraw_keeps_the_button_and_the_selection(self):
        r = pu.run_page(pu.HUB_FX + r"""
FakeEl.prototype.focus = function () { document.activeElement = this; };
FakeEl.prototype.querySelectorAll = function (sel) { const t = sel.toUpperCase().split(",");
  return [...this.walk()].filter(e => t.includes(e.tagName)); };
FakeEl.prototype.setSelectionRange = function (a, b) { this.selectionStart = a; this.selectionEnd = b; };
if (!await openScreen(setupOf(HUB2))) return null;
const removes = () => buttons().filter(b => b.textContent === "Remove");
const was = removes()[1]; was.focus(); renderSetup();
const out = [was !== removes()[1], document.activeElement === removes()[1]];
joinMade = { name: "n", port: 1, line: "cthub-abcdef", code: "ctjoin-abcdef", valid_until: T1, ipv4: [] }; renderSetup();
const code = () => field("Join code to copy"); const c = code(); c.focus(); c.setSelectionRange(2, 7); renderSetup();
out.push(c !== code(), document.activeElement === code(), [code().selectionStart, code().selectionEnd]);
return out;
""")
        self.assertEqual(r, [True, True, True, True, [2, 7]])


@unittest.skipUnless(NODE, "node is not installed")
class ProfileChips(unittest.TestCase):
    def test_wsl_and_no_profile_are_two_chips(self):
        r = pp.run_page(pp.TWO + r"""
const d = two(); d.groups.notparked.push(item("w1", { host: "wsl" }), item("n1", {})); showSnap(d);
const chips = chipList("profiles"); tick("profiles", "w:"); return [chips.map(c => [c[0], c[1]]), shown()];""")
        self.assertIn(["w:", "WSL"], r[0])
        self.assertIn(["p:", "No profile"], r[0])
        self.assertEqual(len(r[1]), 1, r[1])
        self.assertIn("w1", r[1][0])


@unittest.skipUnless(NODE, "node is not installed")
class HomeLink(unittest.TestCase):
    def test_only_this_machine_gets_the_link(self):
        for host, hidden in (("127.0.0.1", False), ("localhost", False), ("[::1]", False), ("office-laptop", True),
                             ("192.168.1.20", True)):
            r = pa.run_page('return box("home").hidden;', setup="location.hostname = %s;" % json.dumps(host))
            self.assertIs(r, hidden, host)

    def test_markup(self):
        page = pa.page_text()
        self.assertIn('<a id="home" href="/" hidden>&larr; This machine</a>', page)
        self.assertLess(page.index("<h1>All machines</h1>"), page.index('id="home"'))
        self.assertIn("#home[hidden]{display:none}", page)
        self.assertIn("min-height:28px", page)


# ---------------------------------------------------------------- 6: the backup clone and its log
class BackupPlace(unittest.TestCase):
    def test_a_work_shell_uses_the_default_folder(self):
        with tempfile.TemporaryDirectory() as d:
            work = os.path.join(d, ".claude-work")
            os.makedirs(work)
            with unittest.mock.patch.dict(os.environ, {"HOME": d, "USERPROFILE": d, "CLAUDE_CONFIG_DIR": work}):
                for name in ("TRACKER_HOME", "TRACKER_BACKUP"):
                    os.environ.pop(name, None)
                default = os.path.join(d, ".claude")
                self.assertEqual(os.path.normcase(tracker.default_home()), os.path.normcase(default))
                self.assertEqual(tracker.backup_dir(), os.path.join(tracker.default_home(), "tracker-backup"))
                ok, _ = tracker.run_backup()   # no clone: says so, in the default folder's log
                self.assertFalse(ok)
                self.assertTrue(os.path.isfile(os.path.join(default, "tracker.log")))
                self.assertFalse(os.path.exists(os.path.join(work, "tracker.log")))
                self.assertIn("no clone at", tracker.last_backup()["last"])

    def test_the_task_script_clones_there(self):
        with open(os.path.join(ROOT, "install-backup-task.ps1"), encoding="utf-8-sig") as f:
            code = [x for x in f.read().splitlines() if not x.lstrip().startswith("#")]
        [base] = [x for x in code if x.startswith("$base = ")]
        self.assertTrue(base.startswith('$base = Join-Path $env:USERPROFILE ".claude"'), base)


if __name__ == "__main__":
    unittest.main()
