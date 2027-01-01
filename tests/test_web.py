"""Tests for the browser page (tracker_web.py). Run: python -m unittest discover -s tests"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from test_tracker import end, publish, start  # noqa: E402

OLD_ID, TRACKED_ID = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        d = cls.dir.name
        with open(os.path.join(d, "session-events.jsonl"), "w") as f:
            f.write(json.dumps(start("bbbb2222", 0, cwd=d)) + "\n" + json.dumps(end("bbbb2222", 5)) + "\n")
            for e in (start("cccc3333", 0, pid=7, cwd=d, entry="sdk-cli"), end("cccc3333", 5, reason="clear", pid=7),   # /clear
                      start("dddd4444", 5, pid=7, source="clear", cwd=d, entry="sdk-cli"), end("dddd4444", 9, pid=7)):
                f.write(json.dumps(e) + "\n")
        os.makedirs(os.path.join(d, "projects", "p"))
        for sid, n in ((OLD_ID, 1), (TRACKED_ID, 2)):
            with open(os.path.join(d, "projects", "p", sid + ".jsonl"), "w") as f:
                f.write("".join(publish(f"https://claude.ai/artifact/{n}{i}", f"t{i}", i) for i in range(n)))
        with open(os.path.join(d, "tracker-legacy.json"), "w") as f:
            json.dump([{"name": "Old one", "session_id": OLD_ID, "cwd": r"C:\old"}, {"name": "v4.29.0 x v1", "cwd": r"C:\b"},
                       {"name": "Bad ID", "session_id": ["x"], "cwd": r"C:\c"}, {"name": "Bad ID 2", "session_id": 5}], f)
        with open(os.path.join(d, "session-intent.jsonl"), "w") as f:
            f.write(json.dumps({"at": "2026-11-29T10:00:00+08:00", "session_id": TRACKED_ID, "intent": "park",
                                "name": "tracked", "cwd": d}) + "\n")
        cls.port = free_port()
        env = dict(os.environ, TRACKER_HOME=d, TRACKER_PORT=str(cls.port))
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(cls.base + "/ping", timeout=1)
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.dir.cleanup()

    def get(self, p):
        with urllib.request.urlopen(self.base + p, timeout=5) as r:
            return r.read().decode()

    def fetch(self, p):
        with urllib.request.urlopen(self.base + p, timeout=10) as r:
            return r.headers.get("Content-Type"), r.read()

    def test_manifest_icons_and_service_worker(self):
        ctype, body = self.fetch("/manifest.webmanifest")
        self.assertTrue(ctype.startswith("application/manifest+json"))
        m = json.loads(body)
        self.assertEqual((m["start_url"], m["display"]), ("/", "standalone"))
        self.assertEqual(m["launch_handler"], {"client_mode": "focus-existing"})   # one app window (#17)
        self.assertEqual(m["name"], "Claude sessions")    # also the Start-menu shortcut open-app looks for
        for icon in m["icons"]:
            ctype, png = self.fetch(icon["src"])
            self.assertEqual(ctype, "image/png")
            self.assertEqual(png[:4], b"\x89PNG")
        ctype, sw = self.fetch("/sw.js")
        self.assertTrue(ctype.startswith("text/javascript"))
        self.assertNotIn(b"cache", sw.lower().replace(b"caches nothing", b""))
        self.assertNotIn(b"fetch", sw)          # never answers requests itself, so the token page is always fresh
        page = self.get("/")
        self.assertIn('rel="manifest" href="/manifest.webmanifest"', page)
        self.assertIn('serviceWorker.register("/sw.js")', page)
        self.assertIn("badge(n)", page)

    def post(self, body, token, host=None):
        req = urllib.request.Request(self.base + "/api/dismiss", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Tracker-Token": token})
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def token(self):
        return re.search(r'const TOKEN="([^"]+)"', self.get("/")).group(1)

    # ---- the ❓ patterns panel (#19)

    def asks(self, body, tok=None, raw=None):
        """POST /api/asks-test: (status, parsed JSON answer)."""
        data = raw if raw is not None else json.dumps(body, ensure_ascii=False).encode()
        req = urllib.request.Request(self.base + "/api/asks-test", data=data, method="POST",
                                     headers={"X-Tracker-Token": tok if tok is not None else self.token(),
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def set_patterns(self, pats):
        p = os.path.join(self.dir.name, "tracker-config.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ask_patterns": pats}, f)
        self.addCleanup(self.unset_config, p)

    @staticmethod
    def unset_config(p):
        """The server's notifier reads the file every second; on Windows a remove fails while it is open, so retry,
        and leave {} (the same as no file) if it never succeeds."""
        for _ in range(40):
            try:
                return os.remove(p)
            except PermissionError:
                time.sleep(0.05)
        with open(p, "w") as f:
            f.write("{}")

    def test_asks_test_default_matches_a_question(self):
        import tracker
        st, j = self.asks({"text": "Done.\n\nShall I push?"})
        self.assertEqual(st, 200)
        self.assertEqual(j, {"patterns": [tracker.DEFAULT_ASK], "skipped": [], "match": tracker.DEFAULT_ASK,
                             "paragraph": "Shall I push?", "paragraphs": 1, "tested": ["Shall I push?"]})

    def test_asks_test_with_ask_paragraphs_agrees_with_the_command_line(self):
        """#26: with "ask_paragraphs": 3 a question above a trailing list matches, on the panel and in the CLI."""
        import tracker
        p = os.path.join(self.dir.name, "tracker-config.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ask_paragraphs": 3}, f)
        self.addCleanup(self.unset_config, p)
        text = "The PR will say Refs #14 rather than closing it.\n\nMay I push the branch and open the PR?\n\nFiles changed:\n- commands/shared/create-issue-temp.md (new)\n\nNot done yet:\n- Push and PR: waiting for your yes."
        st, j = self.asks({"text": text})
        self.assertEqual((st, j["match"], j["paragraph"], j["paragraphs"]),
                         (200, tracker.DEFAULT_ASK, "May I push the branch and open the PR?", 3))
        self.assertEqual(len(j["tested"]), 3)
        cli = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "asks", "--test", text],
                             env=dict(os.environ, TRACKER_HOME=self.dir.name), capture_output=True, text=True,
                             encoding="utf-8", timeout=30)
        self.assertEqual(cli.returncode, 0, cli.stdout)
        self.assertIn("match: " + tracker.DEFAULT_ASK, cli.stdout)

    def test_asks_test_no_match_shows_the_paragraph(self):
        st, j = self.asks({"text": "Question: which site first?\n\nDone, pushed."})
        self.assertEqual(st, 200)
        self.assertIsNone(j["match"])
        self.assertEqual(j["paragraph"], "Done, pushed.")

    def test_asks_test_empty_text_returns_the_lists_only(self):
        """The panel posts "" when it opens, to show the patterns without a result."""
        st, j = self.asks({"text": ""})
        self.assertEqual(st, 200)
        self.assertIsNone(j["match"])
        self.assertEqual(j["paragraph"], "")
        self.assertEqual(len(j["patterns"]), 1)

    def test_asks_test_uses_the_config_and_shows_a_skipped_pattern(self):
        import tracker
        self.set_patterns(["^Question:", "default", "([bad", 5])
        st, j = self.asks({"text": "Intro\n\nQuestion: which site first"})
        self.assertEqual(st, 200)
        self.assertEqual(j["patterns"], ["^Question:", tracker.DEFAULT_ASK])
        self.assertEqual(j["match"], "^Question:")
        self.assertEqual([p for p, _ in j["skipped"]], ["([bad", "5"])
        self.assertTrue(all(isinstance(why, str) and why for _, why in j["skipped"]))

    def test_asks_test_agrees_with_the_command_line(self):
        self.set_patterns(["^Question:"])
        env = dict(os.environ, TRACKER_HOME=self.dir.name)
        for text in ("Question: which site first", "Shall I push?", "Done, pushed."):
            cli = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "asks", "--test", text], env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=30)
            _, j = self.asks({"text": text})
            self.assertEqual(cli.returncode == 0, j["match"] is not None, text)
            if j["match"]:
                self.assertIn(f"match: {j['match']}", cli.stdout)

    def test_asks_test_refuses_a_missing_token_and_a_bad_body(self):
        self.assertEqual(self.asks({"text": "x?"}, tok="")[0], 403)
        for raw in (b"", b"not json", b"[1]", json.dumps({"txt": "x"}).encode(), json.dumps({"text": 5}).encode(),
                    b"\xff\xfe", b"[" * 5000):
            st, j = self.asks(None, raw=raw)
            self.assertEqual((st, j), (400, {"error": "bad body"}), raw)

    def test_asks_test_a_long_reply_trimmed_like_the_page_still_matches(self):
        """The page keeps the UTF-8 body at 9,000 bytes or less (askBody): first the tested paragraphs only (the
        last one here: no "ask_paragraphs" set), then, if that is still too long, text dropped from its front."""
        def page_body(text):
            size = lambda s: len(json.dumps({"text": s}, ensure_ascii=False).encode())   # noqa: E731
            if size(text) <= 9000:
                return json.dumps({"text": text}, ensure_ascii=False).encode()
            text = re.split(r"\n\s*\n", text.strip())[-1].strip()[-9000:]
            while size(text) > 9000:
                text = text[(size(text) - 9000 + 5) // 6:]   # Math.ceil(over / 6), as the page does
            return json.dumps({"text": text}, ensure_ascii=False).encode()

        text = "─" * 6000 + "\n\nShall I push?"
        self.assertGreater(len(json.dumps({"text": text}, ensure_ascii=False).encode()), 10000)
        st, j = self.asks(None, raw=page_body(text))
        self.assertEqual((st, j["paragraph"]), (200, "Shall I push?"))
        self.assertIsNotNone(j["match"])
        # one paragraph of 6,000 "─" ending in a question: its front is dropped, its end still matches
        st, j = self.asks(None, raw=page_body("─" * 6000 + " Shall I push?"))
        self.assertEqual(st, 200)
        self.assertIsNotNone(j["match"])
        self.assertTrue(j["paragraph"].endswith("Shall I push?"))

    def test_page_has_the_patterns_panel(self):
        page = self.get("/")
        for s in ('id="askpanel" hidden', 'id="asktext"', 'id="asktest"', "/api/asks-test", "box.append(ch);$(\"#viewbtns\").append(askChip())"):
            self.assertIn(s, page)

    def test_page_knows_its_server_run(self):
        """A page left open across a server restart reloads itself (#17): the run in the page differs from the
        one /api/sessions and /ping report."""
        run = json.loads(self.get("/ping"))["run"]
        self.assertEqual(json.loads(self.get("/ping"))["app"], "claude-tracker")
        self.assertRegex(run, r"^[0-9a-f]{16}$")
        page = self.get("/")
        self.assertIn(f'RUN="{run}"', page)
        self.assertNotIn("__RUN__", page)
        self.assertEqual(json.loads(self.get("/api/sessions"))["run"], run)

    def test_a_removed_area_is_not_kept_ticked_and_no_wsl_line_without_wsl(self):
        page = self.get("/")
        self.assertIn("if(!areas.some(a=>a[0]===k&&!offEnv(a)))onlyArea.delete(k)", page)
        self.assertIn('AREAS.filter(a=>a[3]!=="wsl")', page)

    def test_page_reload_keeps_filters_and_waits_for_the_user(self):
        page = self.get("/")
        self.assertIn('sessionStorage.setItem("pageState"', page)       # filters, search, open rows, scroll
        self.assertIn("restoreState();load();", page)                   # restored before the first load
        self.assertIn("if(holding()||focusWait&&(document.activeElement===", page)  # not mid-press or typing,
        self.assertIn("Date.now()-reloadWait[1]<10000", page)          # but focus holds it 10 s at most
        self.assertIn("reload this page (F5)", page)                    # a stale copy came back: say so

    @unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
    def test_page_script_parses(self):
        blocks = re.findall(r"<script>(.*?)</script>", self.get("/"), re.S)
        self.assertEqual(len(blocks), 2)                # the early theme script and the main script
        for js in blocks:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                f.write(js)
            try:
                r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            finally:
                os.unlink(f.name)

    def test_page_rows_can_be_pinned(self):
        page = self.get("/")
        self.assertIn('<div class="counts" id="pins"></div>', page)              # 📌 Pinned chip + Unpin all
        self.assertIn('fetch("/api/mark",{method:"POST"', page)                   # kept by the server
        self.assertIn("p.onclick=e=>{e.stopPropagation();setPin(i,!isPinned(i))}", page)  # no expand on a pin
        self.assertIn("isPinned(b)-isPinned(a)||(g[0]===\"running\"?isWaiting(b)-isWaiting(a):0)", page)  # first in group
        self.assertIn("(onlyPinned&&!isPinned(i))", page)                         # the tick shows only pinned rows
        self.assertIn("pinned:onlyPinned", page)                                  # kept across a server restart
        self.assertIn('e.key==="marksAt")load(true)', page)                       # app window and tab in step
        self.assertIn('(i.prev||[]).map(p=>"session:"+p)', page)                  # a pin survives /clear

    def test_rows_list_their_ids_before_clear(self):
        d = json.loads(self.get("/api/sessions?all=1"))
        rows = {i["id"]: i for g in d["groups"].values() for i in g}
        self.assertEqual(rows["dddd4444"]["prev"], ["cccc3333"])   # the page keeps pins made before /clear (headless pair)
        self.assertEqual(rows["bbbb2222"]["prev"], [])

    # ---- comments on rows (💬)

    def comment(self, body, tok=None):
        """POST /api/comment: (status, parsed answer). Sent as UTF-8, as the page sends it."""
        req = urllib.request.Request(self.base + "/api/comment", data=json.dumps(body, ensure_ascii=False).encode(),
                                     method="POST", headers={"Content-Type": "application/json",
                                                             "X-Tracker-Token": tok or self.token()})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def row(self, sid):
        d = json.loads(self.get("/api/sessions?all=1"))
        return next(i for g in d["groups"].values() for i in g if i["id"] == sid)

    def comments_file(self):
        return os.path.join(self.dir.name, "tracker-comments.json")

    def tearDown(self):
        if os.path.exists(self.comments_file()):
            os.remove(self.comments_file())

    def test_comment_add_shows_on_the_row_and_delete_removes_it(self):
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "  check the WSL box  "})
        self.assertEqual((st, j["ok"], j["message"]), (200, True, "comment added"))
        self.assertEqual([x["text"] for x in j["comments"]], ["check the WSL box"])   # trimmed
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "second, ü 日本 😀\nline 2"})
        self.assertEqual(st, 200)
        got = self.row("bbbb2222")["comments"]
        self.assertEqual([x["text"] for x in got], ["check the WSL box", "second, ü 日本 😀\nline 2"])  # oldest first
        self.assertEqual(self.row(TRACKED_ID)["comments"], [])
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "delete": got[0]["id"]})
        self.assertEqual((st, j["message"]), (200, "comment deleted"))
        self.assertEqual([x["text"] for x in self.row("bbbb2222")["comments"]], ["second, ü 日本 😀\nline 2"])
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "delete": "nope"})
        self.assertEqual((st, j["message"]), (400, "comment not found"))

    def test_comment_edit_replaces_the_text_and_marks_it_edited(self):
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "first"})
        cid = j["comments"][0]["id"]
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "edit": cid, "text": "first"})
        self.assertEqual((st, j["message"]), (200, "no change"))
        self.assertNotIn("edited", j["comments"][0])
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "edit": cid, "text": " better \n"})
        self.assertEqual((st, j["message"]), (200, "comment edited"))
        x = self.row("bbbb2222")["comments"][0]
        self.assertEqual((x["id"], x["text"]), (cid, "better"))          # same comment, same place
        self.assertTrue(x["edited"] >= x["at"])
        for body, why in (({"edit": cid, "text": "  "}, "empty comment"), ({"edit": "nope", "text": "x"}, "comment not found"),
                          ({"edit": cid, "text": "x" * 2001}, "too long: at most 2000 characters")):
            self.assertEqual(self.comment(dict(body, kind="session", id="bbbb2222")), (400, {"ok": False, "message": why}))
        self.assertEqual(self.row("bbbb2222")["comments"][0]["text"], "better")

    def test_page_comment_links_slide_and_diff_menu(self):
        page = self.get("/")
        self.assertIn('lnk("edit","Change this comment"', page)                 # small links, not buttons
        self.assertIn('lnk("delete","Delete this comment (asks first)",()=>delComment(i,x))', page)
        self.assertIn('if(!sure("Delete this comment?', page)
        self.assertIn('await once(i,ta,{edit:x.id,text},', page)
        self.assertIn('function sendKey(e){return e.key==="Enter"&&!e.shiftKey&&!e.isComposing', page)  # Enter sends
        self.assertEqual(page.count("if(sendKey(e)){e.preventDefault();"), 2)  # the add box and the edit box
        self.assertIn("openCmt:[...openCmt],drafts,edits,", page)               # an open edit survives a restart
        self.assertIn('.cwrap.on{grid-template-rows:1fr;', page)                # slides like a row's details
        self.assertIn('cp.classList.toggle("on",on)', page)
        self.assertIn('"Show diff ▾ "+rs.length', page)                         # several repos: one menu button
        self.assertIn('b.onclick=e=>{e.stopPropagation();repoMenu(i,b)};a.append(b)}', page)

    def test_comment_refuses_bad_requests_and_changes_nothing(self):
        self.assertEqual(self.comment({"kind": "session", "id": "bbbb2222", "text": "x"}, tok="wrong")[0], 403)
        for body, why in (({"kind": "session", "id": "zzzz", "text": "x"}, "not found"),
                          ({"kind": "legacy", "id": OLD_ID, "text": "x"}, "comments are for session rows only"),
                          ({"kind": "session", "id": "bbbb2222", "text": "   "}, "empty comment"),
                          ({"kind": "session", "id": "bbbb2222", "text": 5}, "empty comment"),
                          ({"kind": "session", "id": "bbbb2222", "text": "é" * 2001}, "too long: at most 2000 characters")):
            self.assertEqual(self.comment(body), (400, {"ok": False, "message": why}))
        self.assertFalse(os.path.exists(self.comments_file()))
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "é" * 2000})   # 4,000 bytes: fits
        self.assertEqual(st, 200)

    def test_comment_made_before_clear_stays_on_the_row(self):
        with open(self.comments_file(), "w", encoding="utf-8") as f:
            json.dump({"cccc3333": [{"id": "a1", "at": "2026-11-29T10:01:00+08:00", "text": "before /clear"}]}, f)
        st, j = self.comment({"kind": "session", "id": "dddd4444", "text": "after"})
        self.assertEqual([x["text"] for x in j["comments"]], ["before /clear", "after"])
        st, j = self.comment({"kind": "session", "id": "dddd4444", "delete": "a1"})   # deletable from the new row
        self.assertEqual([x["text"] for x in j["comments"]], ["after"])

    def test_unreadable_comments_file_is_never_overwritten(self):
        with open(self.comments_file(), "w", encoding="utf-8") as f:
            f.write("{not json")
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "x"})
        self.assertEqual(st, 400)
        self.assertIn("cannot read tracker-comments.json", j["message"])
        with open(self.comments_file(), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")                            # the notes are left for the owner
        self.assertEqual(self.row("bbbb2222")["comments"], [])                 # and the list still loads

    def test_comment_write_keeps_entries_it_does_not_understand(self):
        odd = {"x1": [{"id": "a", "text": None}, "loose"], "x2": "note", "bbbb2222": [{"id": "k", "at": "", "text": "kept"}, 7]}
        with open(self.comments_file(), "w", encoding="utf-8") as f:
            json.dump(odd, f)
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "new"})
        self.assertEqual(st, 200)
        self.assertEqual([x["text"] for x in j["comments"]], ["kept", "new"])     # the page sees good ones only
        with open(self.comments_file(), encoding="utf-8") as f:
            c = json.load(f)
        self.assertEqual((c["x1"], c["x2"], c["bbbb2222"][:2]), (odd["x1"], "note", odd["bbbb2222"]))  # all kept
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "delete": "k"})
        with open(self.comments_file(), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["bbbb2222"][0], 7)                     # a delete leaves the rest too

    def test_comment_refuses_a_row_entry_that_is_not_a_list(self):
        with open(self.comments_file(), "w", encoding="utf-8") as f:
            json.dump({"bbbb2222": "hand-written note"}, f)
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "text": "x"})
        self.assertEqual(st, 400)
        self.assertIn("nothing changed", j["message"])
        with open(self.comments_file(), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"bbbb2222": "hand-written note"})

    def test_page_comment_review_fixes(self):
        page = self.get("/")
        self.assertIn('!document.querySelector(".repomenu")&&!typing()){waitDue=false;show()', page)
        self.assertIn("function takeList(d,my,auto){fixComments(d,my);", page)    # an older reply cannot undo a change
        self.assertIn("function setComments(i,list){cmtFix[key(i)]=[loadSeq,list];", page)
        self.assertIn("savePageState();setTimeout(()=>location.reload(),1200);return null}", page)   # 403 keeps text
        self.assertIn("also copies them to your private backup repo", page)

    def test_comment_without_a_usable_id_is_hidden_kept_and_bad_ids_refused(self):
        with open(self.comments_file(), "w", encoding="utf-8") as f:
            json.dump({"bbbb2222": [{"at": "", "text": "no id"}, {"id": "", "text": "empty id"}, {"id": "ok", "at": "", "text": "fine"}]}, f)
        self.assertEqual([x["text"] for x in self.row("bbbb2222")["comments"]], ["fine"])   # page cannot edit those
        for bad in ({"edit": None, "text": "x"}, {"delete": None}, {"edit": "", "text": "x"}, {"delete": 5}):
            self.assertEqual(self.comment(dict(bad, kind="session", id="bbbb2222")),
                             (400, {"ok": False, "message": "bad comment id"}))   # never an add by mistake
        st, j = self.comment({"kind": "session", "id": "bbbb2222", "delete": "ok"})
        with open(self.comments_file(), encoding="utf-8") as f:
            self.assertEqual([x["text"] for x in json.load(f)["bbbb2222"]], ["no id", "empty id"])   # kept

    def test_page_filters_are_in_a_sidebar(self):
        page = self.get("/")
        side = page[page.index('<nav id="side" aria-label="Filters">'):page.index("</nav>")]
        for box in ('id="waits"', 'id="pins"', 'id="counts"', 'id="envs"', 'id="areas"', 'id="bkinfo"', 'id="backup"'):
            self.assertIn(box, side)                                        # every filter box moved, none lost
        self.assertLess(page.index('id="waits"'), page.index('id="counts"'))   # Views first, then State, Project
        self.assertLess(page.index('id="counts"'), page.index('id="areas"'))
        self.assertNotIn('class="filters"', page)
        self.assertIn("#side{flex:none;width:244px;position:sticky;top:0;height:100vh;overflow-y:auto;", page)
        self.assertIn("#side .sec:has(>.counts:empty){display:none}", page)   # no empty Where heading without WSL
        self.assertIn("@media (max-width:1235px){#shell{display:block}", page)   # narrow: sidebar above the list
        # laptop widths: Where and Tasks drop out so the right-hand columns are not cut off (release review)
        self.assertIn("@media (min-width:1253px) and (max-width:1464px){.line{", page)
        self.assertIn(".line>.env,.line>.pend{display:none}}", page)
        self.assertIn("@media (max-width:1252px){.line{", page)
        self.assertIn("@media (max-width:990px){.line{grid-template-columns:16px 14px 1fr 110px 110px}", page)
        # Project split by Windows / WSL: left-aligned like the other sections (.counts centres by default)
        self.assertIn("#side .areagrid{display:flex;flex-direction:column;gap:1px;align-items:stretch}", page)
        self.assertIn("header :is(label,button),#side :is(label,button)", page)   # moved-rows guard sees the sidebar
        self.assertIn('#diffwarn:hover,header:hover,#side:hover")}', page)   # pointer on a filter holds the list
        self.assertIn('||$("header").contains(t)||$("#side").contains(t)))return;', page)   # and guards its clicks

    def test_page_backup_text_links_to_the_repo(self):
        page = self.get("/")
        self.assertIn('if(/^https:\\/\\//.test(b.url||"")){const a=el("a",null,t);a.href=b.url;a.target="_blank";'
                      'a.rel="noopener noreferrer";s.append(a)}else s.append(t);', page)
        self.assertIn("url", json.loads(self.get("/api/sessions"))["backup"])

    def test_page_release_review_fixes(self):
        page = self.get("/")
        self.assertIn("if(sending.has(k))return;sending.add(k);ta.readOnly=true;", page)   # no double add
        self.assertIn("&&!e.repeat}", page)                                       # a held Enter sends once
        self.assertIn("x.comments=list;redrawRow(i)}", page)                      # only that row is rebuilt
        self.assertIn('takeMarks(d,my);\n if(auto', page.replace("\r\n", "\n"))   # applied like any load
        self.assertIn("const was=onScreen();redraw();if(onScreen()!==was){movedAt=Date.now();needMove=true}", page)
        self.assertIn("function typing(){return!!document.querySelector(\"#main textarea.cmtin:focus\")&&Date.now()-lastMove<STILL}", page)
        self.assertIn("function holding(){return pressing()||selecting()||typing()||", page)
        self.assertIn("t.focus({preventScroll:true});try{t.setSelectionRange(ct[2],ct[3])}", page)   # cursor back

    def test_page_has_comment_bubble_and_panel(self):
        page = self.get("/")
        self.assertIn('fetch("/api/comment"', page)
        self.assertIn('new TextEncoder().encode(body).length>9000', page)        # under the server's 10,000-byte read
        self.assertIn('!!document.querySelector("#main textarea.cmtin:focus")', page)   # no rebuild while typing
        self.assertIn("openCmt:[...openCmt],drafts,", page)                     # kept across a server restart
        self.assertIn('.dirc,.pend,.cost,.art,.env,.cmt{display:none}', page)   # narrow window: no bubble column
        self.assertIn('cb.dataset.n!==String(cmtCount(n))', page)               # count updates while the list is held

    def test_page_artifact_links_have_a_copy_button(self):
        page = self.get("/")
        self.assertIn("d.append(n,copyLink(x.url),", page)                # beside each artifact link
        self.assertIn('b.onclick=()=>copy(url,"a browser or a chat")', page)
        self.assertIn('copyIcon("Copy link")', page)

    def test_page_theme_switch(self):
        page = self.get("/")
        head = page[:page.index("<style>")]
        self.assertIn('localStorage.getItem("theme")', head)          # applied before the first paint
        self.assertIn(":root[data-theme=dark]{", page)                  # Dark forces the dark colours
        self.assertIn(":root:not([data-theme=light])", page)            # Light overrides a dark system
        self.assertIn('const THEMES=[["light","Light",', page)             # menu items, not three buttons
        self.assertIn('["system","System",', page)
        self.assertIn('["dark","Dark",', page)
        self.assertNotIn('class="seg"', page)
        # one Settings screen holds Theme and the Server items; no separate Theme or Server button
        self.assertIn('<button class="btn" id="settings" aria-expanded="false" aria-controls="settingsp"', page)
        self.assertNotIn('id="theme"', page)
        self.assertNotIn('id="stop"', page)
        self.assertIn('radios(p,"Theme","settheme",THEMES,theme,', page)
        self.assertIn('p.append(el("h3","sg","Server")', page)
        self.assertIn('for(const[label,fn,tip]of SERVER_ITEMS)', page)
        self.assertIn('["Restart server",restartServer,', page)
        self.assertIn('["Stop server",stopServer,', page)
        # v1.7.0 review: the button sits in row 2 (done/headless/WSL), not beside the changing backup text
        row2 = page[page.index('id="headless"'):page.index("</header>")]
        self.assertIn('id="settings"', row2)
        self.assertNotIn('id="bkinfo"', row2)                           # the backup text is in the sidebar

    def test_page_columns_hide_and_time(self):
        page = self.get("/")
        # column names use the row cells' classes, so the narrow-window rules hide a name with its column
        self.assertIn('["namec","Session"],["env","Where"],["sig","State"],["dirc","Project"],["when","Last active"]', page)
        self.assertIn('["pend","Tasks"],["cost","Cost"],["art","Artifacts"]', page)
        self.assertIn("else{box.append(colHead());list.forEach(i=>box.append(row(i)))}", page)
        self.assertNotIn('class="row', page[page.index("function colHead"):page.index("function colHead") + 600])
        # ⧉ copies the resume command, before the folder; artifacts as ↗ n
        self.assertIn('b.className="rcp"', page)
        self.assertIn('"↗ "+arts.length', page)
        # hidden rows: kept like pins, left out of every list (so counts, totals, Expand all) unless shown
        self.assertIn('mark:"hide",on:true', page)
        self.assertIn("function notHiddenAway(i){return showHidden?isHidden(i):!isHidden(i)||onlyWaiting&&isWaiting(i)}", page)
        # review fixes: no ⧉ on a running session; batch Dismiss all not while a batch row is hidden;
        # the hidden list and the time format stay in step between the app window and a tab
        self.assertIn('if(i.resume&&i.state!=="running"&&!copying){', page)
        self.assertIn("list.length===items.length&&!data.batch.some(isHidden)", page)
        self.assertIn('e.key==="marksAt")load(true)', page)
        self.assertIn('if(e.key==="timefmt"){', page)
        self.assertIn('<div class="counts" id="hids"></div><div id="viewbtns"></div>', page)   # buttons after the boxes
        self.assertIn('<h2>Views<button class="more" id="viewmore"', page)                    # ... in the Views ⋯ menu
        self.assertIn("#viewbtns{display:none;position:fixed;", page)
        self.assertIn("#viewbtns.show{display:flex}", page)
        self.assertIn('u.id="unhideall"', page)
        # Last active: ago / clock / both, from the same status() the live patch uses
        self.assertIn('case"parked":return(i.stale?"Park (stale) ":"parked ")+when(i.marked)', page)
        self.assertIn('const TIMEFMTS=[["ago",', page)
        self.assertIn('radios(p,"Last active","settimefmt",TIMEFMTS,timeFmt,', page)
        # one Expand / Collapse button
        self.assertNotIn('id="collapse"', page)
        self.assertIn('$("#expand").textContent=data&&allOpen()?"Collapse all":"Expand all"', page)

    def test_page_search_shortcut(self):
        page = self.get("/")
        self.assertIn('e.key==="/"&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!typing', page)   # not while typing
        self.assertIn('input:not([type=checkbox]):not([type=radio])', page)   # a focused filter box is not typing
        self.assertIn('e.key.toLowerCase()==="e"', page)                                 # Ctrl+E too
        self.assertIn('$("#q").focus();$("#q").select()', page)

    def test_page_row_details_slide_cheaply(self):
        page = self.get("/")
        # closed details leave layout except while sliding, so a rebuild of many rows stays fast
        self.assertIn(".row:not(.open):not(.slide) .detail{display:none}", page)
        self.assertIn('r.classList.add("slide");if(on)void r.offsetHeight;', page)
        # a row mid-slide is snapped to its end before show() compares positions, so it is not a "move"
        show = page[page.index("function show(){"):page.index("const before=onScreen()")]
        self.assertIn('querySelectorAll("#main .row.slide"))r.classList.add("snap")', show)

    def test_api_groups(self):
        d = json.loads(self.get("/api/sessions"))
        self.assertEqual([i["id"] for i in d["groups"]["notparked"]], ["bbbb2222"])
        self.assertEqual(d["groups"]["notparked"][0]["mark"], "")
        self.assertEqual([i["name"] for i in d["legacy"]], ["Old one", "Bad ID", "Bad ID 2"])
        self.assertEqual(len(d["batch"]), 1)

    def test_status_shape_and_host_check(self):
        self.assertEqual(json.loads(self.get("/api/status")), {"available": True, "unknown": 0, "sessions": {}})
        self.assertEqual(json.loads(self.get("/api/status?wsl=0")), {"available": True, "unknown": 0, "sessions": {}})
        self.assertFalse(json.loads(self.get("/api/sessions?all=1&wsl=0"))["wsl"])
        req = urllib.request.Request(self.base + "/api/status", headers={"Host": "evil.example:80"})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(c.exception.code, 403)
        c.exception.close()

    def test_artifacts_in_session_and_old_rows(self):
        d = json.loads(self.get("/api/sessions"))
        self.assertEqual([a["title"] for a in d["legacy"][0]["artifacts"]], ["t0"])
        s = [i for i in d["groups"]["parked"] if i["id"] == TRACKED_ID][0]
        self.assertEqual([a["title"] for a in s["artifacts"]], ["t1", "t0"])

    def test_post_needs_token_and_local_host(self):
        self.assertEqual(self.post({"kind": "legacy", "name": "x"}, "wrong"), 403)
        self.assertEqual(self.post({"kind": "legacy", "name": "x"}, self.token(), host="evil.example:80"), 403)

    def test_dismiss_batch_never_overwrites_an_unreadable_rows_file(self):
        p = os.path.join(self.dir.name, "tracker-legacy.json")
        with open(p) as f:
            good = f.read()
        try:
            with open(p, "w") as f:
                f.write("[{")
            self.assertEqual(self.post({"kind": "batch"}, self.token()), 400)
            with open(p) as f:
                self.assertEqual(f.read(), "[{")
        finally:
            with open(p, "w") as f:
                f.write(good)

    def test_backup_button_without_a_clone_fails_and_is_shown(self):
        req = urllib.request.Request(self.base + "/api/backup", data=b"", method="POST",
                                     headers={"X-Tracker-Token": self.token()})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(c.exception.code, 400)
        self.assertIn("no clone", json.loads(c.exception.read())["message"])
        c.exception.close()
        b = json.loads(self.get("/api/sessions"))["backup"]
        self.assertTrue(b["last"].startswith("backup failed: no clone"))
        self.assertEqual(b["ok_at"], "")

    def test_dismiss_moves_rows(self):
        tok = self.token()
        self.assertEqual(self.post({"kind": "session", "id": "bbbb2222"}, tok), 200)
        self.assertEqual(self.post({"kind": "batch"}, tok), 200)
        d = json.loads(self.get("/api/sessions"))
        self.assertEqual(d["groups"]["notparked"], [])
        self.assertEqual(d["batch"], [])


    def test_open_folder_only_for_a_known_row_and_existing_folder(self):
        tok = self.token()
        for body in ({"kind": "session", "id": "nope"}, {"kind": "legacy", "name": "Old one", "id": OLD_ID},
                     {"kind": "x"}):
            req = urllib.request.Request(self.base + "/api/open", data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "X-Tracker-Token": tok})
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(c.exception.code, 400)
            c.exception.close()
        req = urllib.request.Request(self.base + "/api/open", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(c.exception.code, 403)
        c.exception.close()

    def test_diff_dismiss_route(self):
        req = urllib.request.Request(self.base + "/api/diff-dismiss", data=b'{"kind":"session","id":"x","repo":""}',
                                     method="POST", headers={"X-Tracker-Token": "wrong"})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(c.exception.code, 403)
        c.exception.close()
        req = urllib.request.Request(self.base + "/api/diff-dismiss", data=b'{"kind":"session","id":"x","repo":""}',
                                     method="POST", headers={"X-Tracker-Token": self.token()})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(c.exception.code, 400)
        self.assertEqual(json.loads(c.exception.read())["message"], "no warning to dismiss")
        c.exception.close()

    def test_diff_needs_token_and_local_host(self):
        for headers in ({"X-Tracker-Token": "wrong"}, {"X-Tracker-Token": self.token(), "Host": "evil.example"}):
            req = urllib.request.Request(self.base + "/api/diff", data=b'{"kind":"session","id":"bbbb2222"}',
                                         method="POST", headers=headers)
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(c.exception.code, 403)
            c.exception.close()


class CommentsReplace(unittest.TestCase):
    """Saving comments while the backup copies the file: Windows refuses the replace until the copy is done."""

    def setUp(self):
        import tracker_web
        self.w = tracker_web
        self.dir = tempfile.TemporaryDirectory()
        self.tmp, self.dst = (os.path.join(self.dir.name, n) for n in ("c.tmp", "c.json"))
        with open(self.tmp, "w") as f:
            f.write("new")

    def tearDown(self):
        self.dir.cleanup()

    def test_retries_while_the_file_is_busy(self):
        real, calls = os.replace, []

        def busy_twice(a, b):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(13, "in use")
            real(a, b)
        with unittest.mock.patch.object(self.w.os, "replace", busy_twice), \
                unittest.mock.patch.object(self.w.time, "sleep"):
            self.assertTrue(self.w._replace(self.tmp, self.dst))
        self.assertEqual(len(calls), 3)
        with open(self.dst) as f:
            self.assertEqual(f.read(), "new")

    def test_gives_up_cleanly_and_the_request_says_why(self):
        with unittest.mock.patch.object(self.w.os, "replace", side_effect=PermissionError(13, "in use")), \
                unittest.mock.patch.object(self.w.time, "sleep"):
            self.assertFalse(self.w._replace(self.tmp, self.dst))
        self.assertFalse(os.path.exists(self.tmp))                              # no .tmp left behind
        row = {"id": "s1", "prev": [], "owned": [], "name": "s1"}
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.dir.name}), \
                unittest.mock.patch.object(self.w, "_replace", return_value=False):
            ok, msg = self.w._change_comments(row, ["s1"], "hi", None)
        self.assertEqual((ok, msg), (False, "tracker-comments.json is in use (a backup?): nothing changed, try again"))


class OpenFolder(unittest.TestCase):
    """folder_of/open_folder in-process, with os.startfile mocked so no Explorer window opens."""

    def setUp(self):
        import unittest.mock
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.proj = os.path.join(self.tmp.name, "proj")
        self.root = os.path.join(self.tmp.name, "wslroot")
        os.makedirs(self.home)
        os.makedirs(self.proj)
        os.makedirs(os.path.join(self.root, "home", "u", "work"))
        with open(os.path.join(self.home, "session-events.jsonl"), "w") as f:
            f.write(json.dumps(start("cccc3333", 0, cwd=self.proj)) + "\n")
        with open(os.path.join(self.home, "tracker-legacy.json"), "w") as f:
            json.dump([{"name": "Gone", "session_id": OLD_ID, "cwd": os.path.join(self.tmp.name, "gone")}], f)
        self.env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home})
        self.env.start()
        import tracker_web
        self.w = tracker_web
        self.opened = []
        self.sf = unittest.mock.patch("os.startfile", self.opened.append, create=True)
        self.sf.start()
        self.front = unittest.mock.patch.object(tracker_web, "_safe_front")
        self.front.start()
        self.win = unittest.mock.patch.object(tracker_web, "_explorer_windows", return_value=[])
        self.win.start()

    def tearDown(self):
        self.win.stop()
        self.front.stop()
        self.sf.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_opens_the_sessions_own_folder(self):
        self.assertEqual(self.w.open_folder({"kind": "session", "id": "cccc3333"}), (True, f"opened {self.proj}"))
        self.assertEqual(self.opened, [self.proj])

    def test_missing_folder_or_unknown_row_opens_nothing(self):
        ok, msg = self.w.open_folder({"kind": "legacy", "name": "Gone", "id": OLD_ID})
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("folder not found"), msg)
        self.assertEqual(self.w.open_folder({"kind": "session", "id": "zzz", "cwd": self.proj}), (False, "folder unknown"))
        self.assertEqual(self.opened, [])

    def test_wsl_folder_is_opened_through_the_wsl_share(self):
        import tracker as t
        rows = [{"id": "w1", "host": "wsl", "cwd": "/home/u/work"}]
        cfg = {"distro": "D", "user": "u", "root": self.root, "home": ""}
        import unittest.mock
        with unittest.mock.patch.object(t, "collect", return_value=(rows, [], 0)), \
                unittest.mock.patch.object(t, "wsl_config", return_value=cfg):
            self.assertTrue(self.w.open_folder({"kind": "session", "id": "w1"})[0])
        self.assertEqual(self.opened, [os.path.join(self.root, "home", "u", "work")])


class ShowDiff(OpenFolder):
    """show_diff and repos_of with subprocess mocked: no real git, no viewer, no terminal."""
    test_opens_the_sessions_own_folder = test_missing_folder_or_unknown_row_opens_nothing = None
    test_wsl_folder_is_opened_through_the_wsl_share = None
    PLAN = "pushdiff: windows | branch main | origin/main...HEAD | 2 file(s) | viewer vscode"

    def setUp(self):
        import unittest.mock
        super().setUp()
        os.makedirs(os.path.join(self.proj, ".git"))
        # snapshot() asks git for the version once per process: never through this class's mocked subprocess
        version = unittest.mock.patch.dict(self.w.ts._version_cache, {"v": "test"})
        version.start()
        self.addCleanup(version.stop)
        self.inst = unittest.mock.patch.object(self.w, "diff_installed", return_value=True)
        self.installed = self.inst.start()
        self.addCleanup(lambda: self.w.diff_installed is self.installed and self.inst.stop())

    def tearDown(self):
        """Let the watch threads of this test's diff runs end first: one that logs after TRACKER_HOME is restored
        writes into the real tracker.log."""
        import time
        if getattr(self, "done", None):
            self.done.set()
        end = time.monotonic() + 5
        while self.w._runs and time.monotonic() < end:
            time.sleep(0.01)
        super().tearDown()

    # git pushdiff not installed: no button, and a click says so without running anything
    def test_not_installed_hides_the_button_and_runs_nothing(self):
        self.plan()
        self.installed.return_value = False
        self.assertEqual(self.diff(), (False, self.w.not_installed()))
        self.run_mock.assert_not_called()
        self.popen.assert_not_called()
        rows = [r for g in self.w.snapshot()["groups"].values() for r in g]
        self.assertTrue(rows)
        self.assertTrue(all(r["repos"] == [] for r in rows))
        self.installed.return_value = True
        rows = [r for g in self.w.snapshot()["groups"].values() for r in g]
        self.assertIn([""], [r["repos"] for r in rows])

    def test_git_without_pushdiff_is_explained(self):
        self.plan(1, err="git: 'pushdiff' is not a git command. See 'git --help'.\n")
        self.assertEqual(self.diff(), (False, self.w.not_installed()))
        self.popen.assert_not_called()

    def test_exit_127_shows_the_real_line(self):
        # 127 can be the provider itself or a program it calls: show the shell's line, do not guess
        self.plan(127, err="pushdiff.sh: line 9: delta: command not found\n")
        self.assertEqual(self.diff(), (False, "a program the diff needs was not found: "
                                              "pushdiff.sh: line 9: delta: command not found"))
        self.popen.assert_not_called()

    def test_missing_program_at_click_says_not_installed(self):
        self.plan(exc=FileNotFoundError("git"))
        self.assertEqual(self.diff(), (False, self.w.not_installed()))
        self.popen.assert_not_called()

    # the diff command is a setting (docs/diff-provider.md)
    def config(self, value):
        p = os.path.join(self.home, "tracker-config.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(value, f)
        self.addCleanup(lambda: os.path.exists(p) and os.remove(p))

    def test_diff_command_setting(self):
        w = self.w
        self.assertEqual(w.diff_command(), "git pushdiff")                      # no settings file
        for value, want in [({"diff": {"command": "mydiff  --side"}}, "mydiff --side"),
                            ({"diff": {"command": "C:/tools/d.exe"}}, "C:/tools/d.exe"),
                            ({"diff": {"command": "C:\\tools\\d.exe"}}, ""),     # refused: bash eats a \\
                            ({"diff": {"command": ""}}, ""),                     # turned off
                            ({"diff": {"command": "x; rm -rf ~"}}, ""),          # refused: ; would split the command
                            ({"diff": {"command": 'x "y"'}}, ""),
                            ({"diff": {"command": 5}}, ""),
                            ({"diff": "nonsense"}, "git pushdiff"),
                            ({"diff": {}}, "git pushdiff")]:
            self.config(value)
            with self.subTest(value=value):
                self.assertEqual(w.diff_command(), want)

    def test_custom_command_is_what_runs(self):
        import unittest.mock
        self.config({"diff": {"command": "mydiff --x"}})
        self.plan(0, out=self.PLAN)
        with unittest.mock.patch.object(self.w.shutil, "which", return_value=r"C:\bin\mydiff.EXE"):
            self.assertTrue(self.diff()[0])
        self.assertEqual(self.run_mock.call_args.args[0], [r"C:\bin\mydiff.EXE", "--x", "--plan"])
        self.assertEqual(self.popen.call_args.args[0], [r"C:\bin\mydiff.EXE", "--x"])

    def test_windows_needs_an_exe(self):
        import unittest.mock
        w = self.w
        for found, want in [(r"C:\bin\d.exe", [r"C:\bin\d.exe", "-a"]), (r"C:\bin\d.cmd", None),
                            (r"C:\bin\d.ps1", None), (None, None)]:
            with self.subTest(found=found), unittest.mock.patch.object(w.shutil, "which", return_value=found):
                self.assertEqual(w.win_argv("d -a"), want)
        self.assertEqual(w.win_argv("git pushdiff"), ["git", "pushdiff"])
        self.config({"diff": {"command": "d"}})
        self.plan(0, out=self.PLAN)
        with unittest.mock.patch.object(w.shutil, "which", return_value=r"C:\bin\d.cmd"):
            self.assertEqual(self.diff(), (False, w.not_installed()))
        self.run_mock.assert_not_called()

    def test_failed_check_is_not_repeated_per_folder(self):
        import subprocess as sp
        import unittest.mock
        self.inst.stop()
        w = self.w
        w._diff_cache.clear()
        with unittest.mock.patch.object(w.subprocess, "run", side_effect=sp.TimeoutExpired("wsl.exe", 20)) as run:
            for _ in range(5):
                self.assertTrue(w.diff_installed("wsl", {"distro": "D", "user": "u"}))
            self.assertEqual(run.call_count, 1)
        w._diff_cache.clear()

    def test_refused_command_is_logged_once(self):
        import unittest.mock
        import tracker as t
        self.config({"diff": {"command": "x; y"}})
        self.w._refused[0] = None
        with unittest.mock.patch.object(t, "log") as log:
            for _ in range(4):
                self.assertEqual(self.w.diff_command(), "")
        self.assertEqual(log.call_count, 1)

    def test_turned_off_shows_no_button(self):
        self.inst.stop()
        self.config({"diff": {"command": ""}})
        self.assertFalse(self.w.diff_installed("windows"))
        self.assertEqual(self.w.not_installed(), 'diff is turned off (tracker-config.json, "diff")')
        rows = [r for g in self.w.snapshot()["groups"].values() for r in g]
        self.assertTrue(rows and all(r["repos"] == [] for r in rows))

    def test_presence_check_per_command(self):
        w = self.w
        self.assertEqual(w._presence("git pushdiff")[0],
                         "git config --get alias.pushdiff >/dev/null || command -v git-pushdiff >/dev/null")
        self.assertEqual(w._presence("mydiff --x")[0], "command -v mydiff >/dev/null")

    def test_pushdiff_check(self):
        import subprocess as sp
        import unittest.mock
        self.inst.stop()
        w = self.w
        cfg = {"distro": "D", "user": "u"}
        cases = [  # host, which(), run() result or exception, expected
            ("windows", "C:/bin/git-pushdiff", None, True),
            ("windows", None, sp.CompletedProcess([], 0), True),
            ("windows", None, sp.CompletedProcess([], 1), False),
            ("windows", None, FileNotFoundError("git"), True),    # cannot check: keep the button
            ("wsl", None, sp.CompletedProcess([], 0), True),
            ("wsl", None, sp.CompletedProcess([], 1), False),
            ("wsl", None, sp.TimeoutExpired("wsl.exe", 20), True),
        ]
        for host, which, res, want in cases:
            w._diff_cache.clear()
            kw = {"side_effect": res} if isinstance(res, Exception) else {"return_value": res}
            with self.subTest(host=host, which=which, res=res), \
                    unittest.mock.patch.object(w.shutil, "which", return_value=which), \
                    unittest.mock.patch.object(w.subprocess, "run", **kw) as run:
                self.assertEqual(w.diff_installed(host, cfg), want)
                if host == "wsl":
                    self.assertEqual(run.call_args[0][0][:5], ["wsl.exe", "-d", "D", "-u", "u"])
        w._diff_cache.clear()
        with unittest.mock.patch.object(w.subprocess, "run") as run:
            self.assertFalse(w.diff_installed("wsl", None))   # WSL not set up
            run.assert_not_called()
        w._diff_cache.clear()

    def plan(self, code=0, out="", err="", exc=None):
        import subprocess as sp
        import unittest.mock
        r = sp.CompletedProcess([], code, out, err)
        run = unittest.mock.patch.object(self.w, "_plan", side_effect=exc, return_value=r)
        pop = unittest.mock.patch.object(self.w.subprocess, "Popen")
        self.run_mock, self.popen = run.start(), pop.start()
        self.addCleanup(run.stop)
        self.addCleanup(pop.stop)

    def diff(self, sid="cccc3333", repo=None):
        body = {"kind": "session", "id": sid}
        if repo is not None:
            body["repo"] = repo
        return self.w.show_diff(body)

    def wsl_rows(self, cwd="/home/u/work"):
        """One WSL row whose folder is <root>/home/u/work, with WSL set up."""
        import tracker as t
        import unittest.mock
        rows = [{"id": "w1", "host": "wsl", "cwd": cwd}]
        cfg = {"distro": "Ubuntu-24.04", "user": "u", "root": self.root, "home": ""}
        for p in (unittest.mock.patch.object(t, "collect", return_value=(rows, [], 0)),
                  unittest.mock.patch.object(t, "wsl_config", return_value=cfg)):
            p.start()
            self.addCleanup(p.stop)
        return os.path.join(self.root, "home", "u", "work")

    # repos_of: where a diff can run
    def test_repos_of(self):
        ws = os.path.join(self.tmp.name, "ws")
        for d in ("ws/b-repo/.git", "ws/a-repo/.git", "ws/plain/sub", "wt", "plain2"):
            os.makedirs(os.path.join(self.tmp.name, d))
        with open(os.path.join(self.tmp.name, "wt", ".git"), "w") as f:
            f.write("gitdir: elsewhere\n")
        nested = os.path.join(self.proj, "src", "pkg")
        os.makedirs(nested)
        self.assertEqual(self.w.repos_of(self.proj), [""])                       # the folder is a repo
        self.assertEqual(self.w.repos_of(nested), [""])                          # inside a repo
        self.assertEqual(self.w.repos_of(os.path.join(self.tmp.name, "wt")), [""])  # .git file: a worktree
        self.assertEqual(self.w.repos_of(ws), ["a-repo", "b-repo"])               # workspace: child repos
        top = self.tmp.name   # the parent search stops here, so a .git above the temp folder cannot count
        self.assertEqual(self.w.repos_of(os.path.join(self.tmp.name, "plain2"), stop=top), [])
        self.assertEqual(self.w.repos_of(os.path.join(self.tmp.name, "missing"), stop=top), [])
        os.makedirs(os.path.join(ws, ".x"))
        os.makedirs(os.path.join(self.tmp.name, ".git"))
        self.assertEqual(self.w.repos_of(ws), ["a-repo", "b-repo"])              # a parent repo does not hide them
        self.assertEqual(self.w.repos_of(os.path.join(self.tmp.name, "plain2")), [""])  # inside the parent repo
        import unittest.mock
        with unittest.mock.patch.object(self.w, "MAX_CHILDREN", 1):
            self.assertEqual(self.w.repos_of(ws), [""])                           # too many entries: not listed
        self.assertEqual(self.w.repos_of(None), [])

    def test_snapshot_works_out_repos_once_per_folder_and_remembers_them(self):
        import unittest.mock
        self.w._repos_cache.clear()
        with unittest.mock.patch.object(self.w, "repos_of", wraps=self.w.repos_of) as ro:
            s = self.w.snapshot(show_all=True, wsl=False)
            n = ro.call_count
            self.w.snapshot(show_all=True, wsl=False)
        items = [i for g in s["groups"].values() for i in g]
        self.assertEqual([i["repos"] for i in items if i["id"] == "cccc3333"], [[""]])
        self.assertEqual(n, len({c.args for c in ro.call_args_list}))
        self.assertEqual(ro.call_count, n)   # the second refresh used the remembered results

    def test_wsl_folder_repos_through_the_share(self):
        wsl_dir = self.wsl_rows()
        os.makedirs(os.path.join(wsl_dir, ".git"))
        import tracker as t
        self.assertEqual(self.w.repos_of(self.w.local_dir("/home/u/work", "wsl", t.wsl_config())), [""])
        self.assertIsNone(self.w.local_dir("/home/u/work", "wsl", {}))

    # Windows rows
    def test_normal_plan_starts_one_pushdiff_in_the_session_folder(self):
        self.plan(0, self.PLAN + "\npushdiff: note: uncommitted changes are not included\n")
        self.assertEqual(self.diff(), (True, self.PLAN))
        self.assertEqual(self.run_mock.call_args.args, (["git", "pushdiff", "--plan"], self.proj))
        self.assertEqual(self.popen.call_count, 1)
        a = self.popen.call_args
        self.assertEqual(a.args[0], ["git", "pushdiff"])
        self.assertEqual((a.kwargs["cwd"], a.kwargs["creationflags"]), (self.proj, self.w.NO_WINDOW))

    def test_workspace_click_runs_in_that_child_repo_only(self):
        import shutil
        shutil.rmtree(os.path.join(self.proj, ".git"))
        for n in ("repo-a", "repo-b"):
            os.makedirs(os.path.join(self.proj, n, ".git"))
        self.plan(0, self.PLAN + "\n")
        self.assertTrue(self.diff(repo="repo-b")[0])
        child = os.path.join(self.proj, "repo-b")
        self.assertEqual(self.run_mock.call_args.args[1], child)
        self.assertEqual(self.popen.call_args.kwargs["cwd"], child)
        for bad in ("", "other", "..", "../x", "repo-a\\..\\.."):
            with self.subTest(repo=bad):
                self.assertFalse(self.diff(repo=bad)[0])
        self.assertEqual(self.popen.call_count, 1)

    def test_plain_folder_runs_nothing(self):
        import shutil
        shutil.rmtree(os.path.join(self.proj, ".git"))
        self.plan(0, self.PLAN + "\n")
        self.assertEqual(self.diff(), (False, "no git repository in this folder"))
        self.run_mock.assert_not_called()
        self.popen.assert_not_called()

    def test_outcomes_that_start_nothing(self):
        import subprocess as sp
        cases = [(dict(code=0, out="pushdiff: nothing to show\n"), "nothing to show: no unpushed commits"),
                 (dict(code=2, err="pushdiff: fetch failed; comparing with the last fetched copy\n"
                                   "pushdiff: branch 'x' has no remote copy\n  compare with a ref:  git pushdiff <ref>\n"
                                   "  or push it first:    git push -u origin x\n"),
                  "nothing opened: no remote branch to compare with. compare with a ref: git pushdiff <ref> / "
                  "or push it first: git push -u origin x"),
                 (dict(code=1, err="fatal: something\npushdiff: viewer not found\n"), "pushdiff: viewer not found"),
                 (dict(exc=sp.TimeoutExpired("git", 30)), "diff failed, see tracker.log"),
                 (dict(exc=OSError("no git")), "diff failed, see tracker.log"),
                 (dict(code=3, err="odd\n"), "diff failed, see tracker.log")]
        for kw, msg in cases:
            with self.subTest(msg=msg):
                self.plan(**kw)
                self.assertEqual(self.diff(), (False, msg))
                self.popen.assert_not_called()

    def test_plan_timeout_ends_the_whole_tree(self):
        import subprocess as sp
        import unittest.mock
        proc = unittest.mock.Mock(pid=42, args=[], returncode=None)
        proc.communicate.side_effect = [sp.TimeoutExpired("git", 30), ("", "")]
        with unittest.mock.patch.object(self.w.subprocess, "Popen", return_value=proc) as pop, \
                unittest.mock.patch.object(self.w.subprocess, "run") as run:
            with self.assertRaises(sp.TimeoutExpired):
                self.w._plan(["git", "pushdiff", "--plan"], self.proj)
        self.assertEqual(pop.call_args.args[0], ["git", "pushdiff", "--plan"])
        self.assertEqual((pop.call_args.kwargs["creationflags"], pop.call_args.kwargs["errors"]), (self.w.NO_WINDOW, "replace"))
        self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "42"])

    def test_unknown_row_runs_nothing(self):
        self.plan(0, self.PLAN + "\n")
        self.assertEqual(self.diff("zzz"), (False, "folder unknown"))
        self.run_mock.assert_not_called()
        self.popen.assert_not_called()

    # WSL rows
    def test_wsl_plan_then_one_windows_terminal_tab(self):
        import unittest.mock
        os.makedirs(os.path.join(self.wsl_rows("/home/u/work"), "a;b", ".git"))
        plan = "pushdiff: linux | branch main | origin/main...HEAD | 1 file(s) | viewer delta"
        self.plan(0, "Welcome banner from .profile\n" + plan + "\n")
        with unittest.mock.patch.object(self.w.shutil, "which", return_value=r"C:\wt\wt.exe"):
            self.assertEqual(self.diff("w1", "a;b"), (True, plan))
        self.assertEqual(self.run_mock.call_args.args, (["wsl.exe", "-d", "Ubuntu-24.04", "-u", "u", "--cd", "/home/u/work/a;b",
                                                         "--", "bash", "-lc", "git pushdiff --plan"], None))
        self.assertEqual(self.popen.call_count, 1)
        self.assertEqual(self.popen.call_args.args[0],
                         [r"C:\wt\wt.exe", "-w", "0", "new-tab", "--title", "diff a\\;b", "--suppressApplicationTitle",
                          "wsl.exe", "-d", "Ubuntu-24.04", "-u", "u", "--cd", "/home/u/work/a\\;b", "--", "bash", "-lc",
                          "git pushdiff\\; exec bash"])
        self.assertEqual(self.popen.call_args.kwargs["creationflags"], self.w.NO_WINDOW)

    def test_wsl_folder_with_a_quote_is_refused(self):
        wsl_dir = self.wsl_rows()
        os.makedirs(os.path.join(wsl_dir, "x'y", ".git"))
        self.plan(0, "pushdiff: linux | x\n")
        import tracker as t
        import unittest.mock
        rows = [{"id": "w1", "host": "wsl", "cwd": '/home/u/work/x"y'}]
        with unittest.mock.patch.object(t, "collect", return_value=(rows, [], 0)), \
                unittest.mock.patch.object(self.w, "repos_of", return_value=[""]), \
                unittest.mock.patch.object(self.w, "_checked", return_value=("C:\\x", "")):
            ok, msg = self.diff("w1")
        self.assertFalse(ok)
        self.assertIn("cannot be passed to Windows Terminal", msg)
        self.run_mock.assert_not_called()
        self.popen.assert_not_called()

    def test_wsl_root_folder_keeps_a_slash(self):
        import unittest.mock
        import tracker as t
        self.plan(0, "pushdiff: linux | x\n")
        rows = [{"id": "w1", "host": "wsl", "cwd": "/"}]
        cfg = {"distro": "D", "user": "u", "root": self.root, "home": ""}
        with unittest.mock.patch.object(t, "collect", return_value=(rows, [], 0)), \
                unittest.mock.patch.object(t, "wsl_config", return_value=cfg), \
                unittest.mock.patch.object(self.w, "repos_of", return_value=[""]), \
                unittest.mock.patch.object(self.w.shutil, "which", return_value="wt.exe"):
            self.diff("w1")
        self.assertEqual(self.run_mock.call_args.args[0][5:7], ["--cd", "/"])

    def test_wsl_outcomes_that_start_nothing(self):
        import subprocess as sp
        import unittest.mock
        os.makedirs(os.path.join(self.wsl_rows(), ".git"))
        for kw, msg in [(dict(code=0, out="pushdiff: nothing to show\n"), "nothing to show: no unpushed commits"),
                        (dict(code=1, err="pushdiff: not inside a git repository\n"), "pushdiff: not inside a git repository"),
                        (dict(exc=sp.TimeoutExpired("wsl", 30)), "diff failed, see tracker.log")]:
            with self.subTest(msg=msg):
                self.plan(**kw)
                with unittest.mock.patch.object(self.w.shutil, "which", return_value="wt.exe"):
                    self.assertEqual(self.diff("w1"), (False, msg))
                self.popen.assert_not_called()

    def test_wsl_without_windows_terminal(self):
        import unittest.mock
        os.makedirs(os.path.join(self.wsl_rows(), ".git"))
        msg = "Windows Terminal not found: run git pushdiff in your WSL terminal"
        self.plan(0, "pushdiff: linux | x | viewer delta\n")
        with unittest.mock.patch.object(self.w.shutil, "which", return_value=None):
            self.assertEqual(self.diff("w1"), (False, msg))
        self.popen.assert_not_called()
        self.popen.side_effect = FileNotFoundError("wt.exe")
        with unittest.mock.patch.object(self.w.shutil, "which", return_value="wt.exe"):
            self.assertEqual(self.diff("w1"), (False, msg))

    def test_wsl_row_without_wsl_setup_runs_nothing(self):
        import tracker as t
        import unittest.mock
        self.plan(0, self.PLAN + "\n")
        rows = [{"id": "w1", "host": "wsl", "cwd": "/home/u/work"}]
        with unittest.mock.patch.object(t, "collect", return_value=(rows, [], 0)), \
                unittest.mock.patch.object(t, "wsl_config", return_value=None):
            self.assertEqual(self.diff("w1"), (False, "WSL not set up"))
            self.assertEqual(self.w.open_folder({"kind": "session", "id": "w1"}), (False, "WSL not set up"))
        self.run_mock.assert_not_called()
        self.popen.assert_not_called()

    # The Windows real run is watched (issue #2): exit 3 keeps its WARNING lines for the page until dismissed
    WARN_ERR = ("pushdiff: WARNING: the repo C:/x changed while the viewer was open (by you, another program or the viewer):\n"
                "pushdiff: WARNING: status lines new since the viewer opened (1):\n"
                "  ?? new.txt\n"
                "unrelated line\n"
                "  not part of it\n"
                "pushdiff: WARNING: if you did not make these changes, check 'git -C \"C:/x\" status' before anything else\n")

    def fake_run(self, code, err=""):
        """Popen for the real run: writes err into the stderr file at start, and wait() blocks until self.done
        is set, then returns code (like a viewer that stays open)."""
        import threading
        import unittest.mock
        self.done = threading.Event()

        def popen(args, **kw):
            if hasattr(kw.get("stderr"), "write"):
                kw["stderr"].write(err.encode("utf-8"))
            p = unittest.mock.Mock()
            p.wait.side_effect = lambda: (self.done.wait(10), code)[1]
            self.files = getattr(self, "files", []) + [kw.get("stderr")]
            return p
        self.popen.side_effect = popen

    def finish(self):
        import time
        self.done.set()
        for _ in range(200):
            with self.w._runs_lock:
                if not self.w._runs:
                    return
            time.sleep(0.01)
        self.fail("the watch thread did not finish")

    def rows(self):
        return {r["id"]: r for g in self.w.snapshot()["groups"].values() for r in g}

    def test_warning_lines(self):
        self.assertEqual(self.w.warning_lines(self.WARN_ERR), [
            "WARNING: the repo C:/x changed while the viewer was open (by you, another program or the viewer):",
            "WARNING: status lines new since the viewer opened (1):", "  ?? new.txt",
            "WARNING: if you did not make these changes, check 'git -C \"C:/x\" status' before anything else"])
        self.assertEqual(self.w.warning_lines("pushdiff: fetch failed\n  hint\n"), [])

    def test_exit_3_is_kept_until_dismissed(self):
        self.plan(0, out=self.PLAN)
        self.fake_run(3, self.WARN_ERR)
        self.assertTrue(self.diff()[0])
        self.assertEqual(self.rows()["cccc3333"]["diff"], {"running": [""], "warnings": []})
        self.finish()
        snap = self.w.snapshot()
        row = {r["id"]: r for g in snap["groups"].values() for r in g}["cccc3333"]
        self.assertEqual(row["diff"], {"running": [], "warnings": [""]})
        [w] = snap["diff_warnings"]
        self.assertEqual((w["key"], w["folder"], w["name"]), (self.w.folder_key(self.proj), self.proj, "proj"))
        self.assertEqual(len(w["lines"]), 4)
        self.assertTrue(os.path.exists(os.path.join(self.home, "diff-warnings.json")))   # survives a restart
        stderr_file = self.files[0].name
        self.assertFalse(os.path.exists(stderr_file))                                  # temp file removed
        self.assertEqual(self.w.dismiss_warning({"id": "nope"}), (False, "no warning to dismiss"))
        self.assertEqual(self.w.dismiss_warning({"id": w["id"]}), (True, "warning dismissed"))
        self.assertEqual(self.w.snapshot()["diff_warnings"], [])
        self.assertEqual(self.w.dismiss_warning({"id": w["id"]}), (False, "no warning to dismiss"))

    def test_exit_0_and_other_codes_keep_nothing(self):
        for code in (0, 130, 1):
            with self.subTest(code=code):
                self.plan(0, out=self.PLAN)
                self.fake_run(code, "pushdiff: WARNING: looks like one\n" if code else "")
                self.assertTrue(self.diff()[0])
                self.finish()
                self.assertEqual(self.w.snapshot()["diff_warnings"], [])
                self.assertEqual(self.rows()["cccc3333"]["diff"], {"running": [], "warnings": []})

    def test_second_click_while_open_is_refused(self):
        self.plan(0, out=self.PLAN)
        self.fake_run(0)
        self.assertTrue(self.diff()[0])
        self.assertEqual(self.diff(), (False, "a diff of this repo is still open: close its viewer first"))
        self.assertEqual(self.popen.call_count, 1)
        self.finish()
        self.fake_run(0)
        self.assertTrue(self.diff()[0])                   # free again once the viewer closed
        self.finish()

    def second_row_same_folder(self):
        with open(os.path.join(self.home, "session-events.jsonl"), "a") as f:
            f.write(json.dumps(start("dddd4444", 1, cwd=self.proj)) + "\n")

    def test_same_folder_from_another_row_is_one_repo(self):
        self.second_row_same_folder()
        self.plan(0, out=self.PLAN)
        self.fake_run(3, self.WARN_ERR)
        self.assertTrue(self.diff("cccc3333")[0])
        self.assertEqual(self.diff("dddd4444"), (False, "a diff of this repo is still open: close its viewer first"))
        rows = self.rows()
        self.assertEqual([rows[i]["diff"]["running"] for i in ("cccc3333", "dddd4444")], [[""], [""]])
        self.finish()
        rows = self.rows()
        self.assertEqual([rows[i]["diff"]["warnings"] for i in ("cccc3333", "dddd4444")], [[""], [""]])

    def test_a_click_during_the_plan_is_refused(self):
        # the folder is reserved before the plan runs (up to 30 s), so a second click cannot start a second viewer
        import subprocess as sp
        seen = []

        def plan(argv, cwd=None):
            seen.append(self.diff())
            return sp.CompletedProcess([], 0, self.PLAN, "")
        self.plan()
        self.run_mock.side_effect = plan
        self.fake_run(0)
        self.assertTrue(self.diff()[0])
        self.assertEqual(seen, [(False, "a diff of this repo is still open: close its viewer first")])
        self.finish()

    def test_folder_is_freed_when_nothing_starts(self):
        import threading
        import unittest.mock
        for setup in ("stop", "popen fails", "no thread"):
            with self.subTest(setup=setup):
                self.plan(1 if setup == "stop" else 0, out=self.PLAN, err="pushdiff: not inside a git repository\n")
                if setup == "popen fails":
                    self.popen.side_effect = OSError("denied")
                if setup == "no thread":
                    self.fake_run(0)
                    with unittest.mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("no")):
                        self.assertTrue(self.diff()[0])     # the viewer opened; only the watching is lost
                    self.done.set()
                else:
                    self.assertFalse(self.diff()[0])
                self.assertEqual(self.w._runs, {})

    def test_bad_entries_in_the_warnings_file_are_skipped(self):
        with open(os.path.join(self.home, "diff-warnings.json"), "w", encoding="utf-8") as f:
            json.dump([{"key": "x", "lines": ["a"]}, {"id": "1", "lines": ["a"]}, "junk",
                       {"id": "2", "key": self.w.folder_key(self.proj), "lines": ["WARNING: kept"]}], f)
        snap = self.w.snapshot()
        self.assertEqual([w["id"] for w in snap["diff_warnings"]], ["2"])
        self.assertEqual(self.rows()["cccc3333"]["diff"]["warnings"], [""])

    def test_old_temp_files_are_swept(self):
        import tempfile
        import time
        d = tempfile.gettempdir()
        old = os.path.join(d, "tracker-diff-oldtest.txt")
        new = os.path.join(d, "tracker-diff-newtest.txt")
        for f in (old, new):
            open(f, "w").close()
        os.utime(old, (time.time() - 2 * 86400,) * 2)
        self.w.sweep_temp()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        os.remove(new)

    def test_wsl_run_is_not_watched(self):
        import unittest.mock
        self.wsl_rows()
        os.makedirs(os.path.join(self.root, "home", "u", "work", ".git"))
        self.plan(0, out=self.PLAN)
        with unittest.mock.patch.object(self.w.shutil, "which", return_value="wt.exe"):
            self.assertTrue(self.diff("w1")[0])
        self.assertEqual(self.popen.call_args.kwargs["stderr"], self.w.subprocess.DEVNULL)
        self.assertEqual(self.w._runs, {})

    # Stop button: ends the open Windows run's process tree (sparing the viewer), then the row shows it closed
    def started_run(self, code=1, err=""):
        self.plan(0, out=self.PLAN)
        self.fake_run(code, err)
        self.assertTrue(self.diff()[0])
        proc = self.w._runs[self.w.folder_key(self.proj)]
        proc.poll.return_value = None
        proc.pid = 4242
        return proc

    def stop(self, sid="cccc3333", repo=""):
        return self.w.stop_diff({"kind": "session", "id": sid, "repo": repo})

    def test_stop_ends_the_run_and_keeps_no_warning(self):
        import unittest.mock
        self.started_run(self.w.STOP_EXIT, self.WARN_ERR)   # a stopped run's warning lines are not kept
        with unittest.mock.patch.object(self.w, "stop_tree", side_effect=lambda pid: (self.done.set(), ([pid], []))[1]) as st:
            ok, msg = self.stop()
        self.assertTrue(ok, msg)
        st.assert_called_once_with(4242)
        self.finish()
        self.assertEqual(self.rows()["cccc3333"]["diff"], {"running": [], "warnings": []})
        self.assertEqual(self.w.snapshot()["diff_warnings"], [])
        with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
            self.assertIn("stopped from the page", f.read())

    def test_stop_refuses_when_nothing_can_be_stopped(self):
        import unittest.mock
        self.addCleanup(self.w._runs.clear)
        with unittest.mock.patch.object(self.w, "stop_tree") as st:
            self.assertEqual(self.stop(), (False, "no diff of this repo is open"))
            self.assertEqual(self.stop(repo="other"), (False, "not a repo here: other"))
            self.assertEqual(self.stop(sid="nope"), (False, "folder unknown"))
            with self.w._runs_lock:
                self.w._runs[self.w.folder_key(self.proj)] = None       # its plan still runs
            self.assertEqual(self.stop(), (False, "the diff is still starting: try again in a moment"))
            proc = unittest.mock.Mock()
            proc.poll.return_value = 0
            with self.w._runs_lock:
                self.w._runs[self.w.folder_key(self.proj)] = proc        # ended, watcher not done yet
            self.assertEqual(self.stop(), (False, "the diff has already ended"))
            st.assert_not_called()
        self.w._runs.clear()

    def test_stop_that_ends_nothing_says_so(self):
        import unittest.mock
        self.started_run()
        for ended in ([], [77]):                  # nothing ended, or only a child and not the provider
            with unittest.mock.patch.object(self.w, "stop_tree", return_value=(ended, [4242])):
                self.assertEqual(self.stop(), (False, "could not stop the diff, see tracker.log"))
        self.finish()

    def test_a_run_that_ends_by_itself_during_the_stop_keeps_its_warning(self):
        import unittest.mock
        proc = self.started_run(3, self.WARN_ERR)

        def gone(pid):                            # it exited 3 just before the stop looked
            proc.poll.return_value = 3
            self.done.set()
            return [], []
        with unittest.mock.patch.object(self.w, "stop_tree", side_effect=gone):
            self.assertEqual(self.stop(), (False, "the diff has already ended"))
        self.finish()
        self.assertEqual(len(self.w.snapshot()["diff_warnings"]), 1)

    def test_a_part_that_could_not_be_ended_is_reported(self):
        import unittest.mock
        self.started_run()
        with unittest.mock.patch.object(self.w, "stop_tree", side_effect=lambda pid: (self.done.set(), ([pid], [99]))[1]):
            ok, msg = self.stop()
        self.assertFalse(ok)
        self.assertIn("1 of its process(es) could not be ended", msg)
        self.finish()

    def test_lock_files_left_by_the_stop_are_named(self):
        import unittest.mock
        os.makedirs(os.path.join(self.proj, ".git", "refs", "remotes"), exist_ok=True)
        old = os.path.join(self.proj, ".git", "old.lock")
        open(old, "w").close()
        os.utime(old, (1, 1))                     # from before the run: not the stop's
        self.started_run()

        def stop(pid):
            for f in ("index.lock", os.path.join("refs", "remotes", "x.lock")):
                open(os.path.join(self.proj, ".git", f), "w").close()
            self.done.set()
            return [pid], []
        with unittest.mock.patch.object(self.w, "stop_tree", side_effect=stop):
            ok, msg = self.stop()
        self.assertTrue(ok)
        self.assertIn("git was interrupted and left index.lock, refs/remotes/x.lock in .git", msg)
        self.assertNotIn("old.lock", msg)
        self.finish()

    def test_stop_of_a_wsl_row_is_refused(self):
        import unittest.mock
        self.wsl_rows()
        with unittest.mock.patch.object(self.w, "stop_tree") as st:
            ok, msg = self.stop("w1")
        self.assertFalse(ok)
        self.assertIn("Windows Terminal tab", msg)
        st.assert_not_called()

    def test_stop_route_is_registered(self):
        self.assertIn('"/api/diff-stop": stop_diff', open(self.w.__file__, encoding="utf-8").read())


    def test_unticked_wsl_box_does_not_read_wsl(self):
        import tracker as t
        import unittest.mock
        with unittest.mock.patch.object(t, "collect", return_value=([], [], 0)) as c:
            self.w.row_of({"kind": "session", "id": "x", "wsl": False})
        self.assertEqual(c.call_args.kwargs["wsl"], False)



class StopTree(unittest.TestCase):
    """stop_tree on a made-up process table: {pid: (parent, created)}."""

    @classmethod
    def setUpClass(cls):
        import tracker_web
        cls.w = tracker_web

    def run_tree(self, tables, gui=(), fails=()):
        """tables: one {pid: (parent, start time)} per look (the last repeats). Returns (ended, killed); the
        pids reported as not ended go to self.failed."""
        import unittest.mock
        killed, gone, it = [], set(), iter(tables)
        last = [None]

        def table():
            return {p: v for p, v in last[0].items() if (p, v[1]) not in gone}   # a reused pid is a new process

        def procs():
            last[0] = next(it, last[0])
            return {p: v[0] for p, v in table().items()}

        def created(pid):
            return table().get(pid, (0, 0))[1]

        def kill(pid, made):
            if pid in fails or created(pid) != made:
                return False
            killed.append(pid)
            gone.add((pid, made))
            return True
        with unittest.mock.patch.object(self.w.t, "log") as log:   # never the real tracker.log
            ended, self.failed = self.w.stop_tree(1, procs=procs, created=created,
                                                  spare=lambda pids: set(gui) & set(pids), kill=kill)
        self.logged = [c.args[0] for c in log.call_args_list]
        return ended, killed

    def test_ends_parents_first_and_spares_the_viewer_and_its_children(self):
        table = {1: (0, 10), 2: (1, 11), 3: (2, 12), 4: (2, 13), 5: (4, 14), 9: (7, 5)}
        ended, killed = self.run_tree([table], gui={4})
        self.assertEqual(killed, [1, 2, 3])          # 4 is a GUI program: it and its child 5 stay; 9 is unrelated
        self.assertEqual(self.logged, ["web diff: stop left 1 GUI process(es) running (the viewer)"])

    def test_a_viewer_found_on_a_later_look_is_spared_too(self):
        first = {1: (0, 10), 2: (1, 11)}
        later = {1: (0, 10), 2: (1, 11), 6: (2, 20)}  # 6 (say a starting Code.exe) appears during the stop
        self.assertEqual(self.run_tree([first, later], gui={6})[1], [1, 2])

    def test_a_reused_pid_is_not_taken_for_a_child(self):
        table = {1: (0, 10), 2: (1, 11), 8: (2, 3)}   # 8 names 2 as parent but is older than 2
        self.assertEqual(self.run_tree([table])[1], [1, 2])

    def test_children_of_a_newer_process_on_an_ended_pid_are_left_alone(self):
        first = {1: (0, 10), 2: (1, 11)}
        later = {1: (0, 10), 2: (5, 30), 7: (2, 31)}  # 2 was ended; pid 2 now belongs to a newer process (made 30)
        self.assertEqual(self.run_tree([first, later])[1], [1, 2])

    def test_children_started_during_the_stop_are_ended_too(self):
        first = {1: (0, 10), 2: (1, 11)}
        later = {1: (0, 10), 2: (1, 11), 6: (2, 20)}   # 2 started 6 before it was ended
        self.assertEqual(self.run_tree([first, later])[1], [1, 2, 6])

    def test_a_provider_that_cannot_be_ended_ends_nothing_else(self):
        table = {1: (0, 10), 2: (1, 11)}
        self.assertEqual(self.run_tree([table], fails={1}), ([], []))
        self.assertEqual(self.failed, [1])

    def test_a_child_that_cannot_be_ended_is_reported(self):
        table = {1: (0, 10), 2: (1, 11), 3: (2, 12)}
        self.assertEqual(self.run_tree([table], fails={2}), ([1, 3], [1, 3]))
        self.assertEqual(self.failed, [2])

    def test_a_child_without_a_start_time_is_reported_and_not_followed(self):
        table = {1: (0, 10), 2: (1, 0), 3: (2, 12)}   # 2's start time cannot be read
        self.assertEqual(self.run_tree([table]), ([1], [1]))
        self.assertEqual(self.failed, [2])

    def test_a_gui_provider_is_still_ended(self):
        table = {1: (0, 10), 2: (1, 11)}
        self.assertEqual(self.run_tree([table], gui={1})[1], [1, 2])

    def test_a_child_on_a_pid_first_seen_as_someone_else_is_ended(self):
        first = {1: (0, 10), 2: (1, 11), 5: (7, 3)}    # 5: an unrelated process
        later = {1: (0, 10), 2: (1, 11), 5: (2, 20)}   # 5 exited; 2 started a child that got pid 5
        self.assertEqual(self.run_tree([first, later])[1], [1, 2, 5])

    def test_a_provider_already_gone_ends_nothing(self):
        table = {2: (1, 11), 3: (2, 12)}              # 1 exited; its pid may be any parent id now
        self.assertEqual(self.run_tree([table]), ([], []))
        self.assertEqual(self.failed, [])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_gui_exe_reads_the_pe_subsystem(self):
        import subprocess
        import time
        here = os.path.dirname(sys.executable)
        for exe, gui in (("python.exe", False), ("pythonw.exe", True)):
            path = os.path.join(here, exe)
            if not os.path.exists(path):
                continue
            with self.subTest(exe=exe):
                p = subprocess.Popen([path, "-c", "import time; time.sleep(5)"])
                try:
                    time.sleep(0.3)
                    self.assertEqual(self.w._gui_exe(p.pid), gui)
                finally:
                    p.kill()
                    p.wait()


class Areas(unittest.TestCase):
    """The page's project areas come from ~/.claude/tracker-config.json, which is optional."""

    def setUp(self):
        import unittest.mock
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        sys.path.insert(0, ROOT)
        import tracker_web
        self.w = tracker_web

    def write(self, text):
        with open(os.path.join(self.tmp.name, "tracker-config.json"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_no_file_means_no_areas(self):
        self.assertEqual(self.w.areas(), [])

    def test_valid_areas_are_kept_and_bad_ones_skipped(self):
        self.write(json.dumps({"areas": [
            {"name": "work", "env": "windows", "folders": ["C:/work", ""]},
            {"name": "linux", "env": "wsl", "folders": ["~/src"]},
            {"name": "no env", "folders": ["C:/x"]}, {"name": "no folders", "env": "wsl", "folders": []},
            {"name": 5, "env": "wsl", "folders": ["~/y"]}, "junk",
            {"name": "a string", "env": "wsl", "folders": "~/z"}, {"name": " ", "env": "wsl", "folders": ["~/b"]}]}))
        self.assertEqual(self.w.areas(), [{"name": "work", "env": "windows", "folders": ["C:/work"]},
                                          {"name": "linux", "env": "wsl", "folders": ["~/src"]}])

    def test_unreadable_file_means_no_areas_and_a_log_line(self):
        self.write('{"areas": [')
        self.assertEqual(self.w.areas(), [])
        self.assertEqual(self.w.areas(), [])
        with open(os.path.join(self.tmp.name, "tracker.log"), encoding="utf-8") as f:
            self.assertEqual(f.read().count("tracker-config.json not read"), 1)   # once, not per refresh


class OneServer(unittest.TestCase):
    def test_second_bind_on_the_same_port_fails(self):
        sys.path.insert(0, ROOT)
        import tracker_web
        cls = getattr(tracker_web, "Server", tracker_web.ThreadingHTTPServer)
        first = cls(("127.0.0.1", 0), tracker_web.Handler)
        try:
            with self.assertRaises(OSError):
                cls(first.server_address, tracker_web.Handler).server_close()
        finally:
            first.server_close()


class Stop(unittest.TestCase):
    def test_stop_needs_token_then_exits(self):
        with tempfile.TemporaryDirectory() as d:
            port = free_port()
            env = dict(os.environ, TRACKER_HOME=d, TRACKER_PORT=str(port))
            proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                for _ in range(50):
                    try:
                        page = urllib.request.urlopen(base + "/", timeout=1).read().decode()
                        break
                    except OSError:
                        time.sleep(0.1)
                tok = re.search(r'const TOKEN="([^"]+)"', page).group(1)

                def stop(token):
                    req = urllib.request.Request(base + "/api/stop", data=b"", method="POST",
                                                 headers={"X-Tracker-Token": token})
                    try:
                        with urllib.request.urlopen(req, timeout=5) as r:
                            return r.status
                    except urllib.error.HTTPError as e:
                        return e.code
                self.assertEqual(stop("wrong"), 403)
                self.assertIsNone(proc.poll())
                self.assertEqual(stop(tok), 200)
                self.assertEqual(proc.wait(10), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)


class Restart(unittest.TestCase):
    """Restart server (#25): a real server restarts itself as a new process on the same port and data folder."""

    def post(self, base, path, token):
        req = urllib.request.Request(base + path, data=b"", method="POST", headers={"X-Tracker-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            with e:
                return e.code

    @staticmethod
    def ping(base):
        try:
            with urllib.request.urlopen(base + "/ping", timeout=1) as r:
                return json.loads(r.read())["run"]
        except (OSError, ValueError):
            return None

    def test_restart_needs_token_then_a_new_run_answers(self):
        d = tempfile.mkdtemp()
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, TRACKER_HOME=d, TRACKER_PORT=str(port))
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tok = None
        try:
            for _ in range(50):
                if self.ping(base):
                    break
                time.sleep(0.1)
            run = self.ping(base)
            tok = re.search(r'const TOKEN="([^"]+)"', urllib.request.urlopen(base + "/", timeout=5)
                            .read().decode()).group(1)
            page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
            self.assertIn("/api/restart", page)
            self.assertIn("Restart server", page)
            self.assertEqual(self.post(base, "/api/restart", "wrong"), 403)
            self.assertIsNone(proc.poll())
            self.assertEqual(self.ping(base), run)
            self.assertEqual(self.post(base, "/api/restart", tok), 200)
            self.assertEqual(proc.wait(10), 0)
            new = None
            for _ in range(150):
                new = self.ping(base)
                if new and new != run:
                    break
                time.sleep(0.1)
            self.assertTrue(new and new != run, "no new run within 15 s")
            tok = re.search(r'const TOKEN="([^"]+)"', urllib.request.urlopen(base + "/", timeout=5)
                            .read().decode()).group(1)
            self.assertEqual(self.post(base, "/api/backup", tok), 400)   # the new token works (no backup clone: 400)
            with open(os.path.join(d, "tracker.log"), encoding="utf-8") as f:
                self.assertIn("page server restarting from the page", f.read())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)
            for _ in range(50):   # a late new server must not be left running: wait up to 5 s for it to answer
                if self.ping(base):
                    break
                time.sleep(0.1)
            if self.ping(base):   # the new server's PID is unknown: stop it through the page, with its own token
                try:
                    tok = re.search(r'const TOKEN="([^"]+)"', urllib.request.urlopen(base + "/", timeout=5)
                                    .read().decode()).group(1)
                except (OSError, AttributeError):
                    pass
                if tok:
                    self.post(base, "/api/stop", tok)
            for _ in range(100):
                if not self.ping(base):
                    break
                time.sleep(0.1)
            time.sleep(1)
            shutil.rmtree(d, ignore_errors=True)

    def test_restart_self_uses_no_window_and_never_raises(self):
        import tracker_web
        calls = []
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            self.assertTrue(tracker_web.restart_self(popen=lambda cmd, **kw: calls.append((cmd, kw))))
            self.assertTrue(os.path.isfile(os.path.join(d, tracker_web.RESTART_LOG)))   # the child's stderr
        cmd, kw = calls[0]
        self.assertEqual(cmd[-2:], ["serve", "--no-browser"])
        self.assertNotIn("env", kw)
        self.assertNotIn("start_new_session", kw)
        if os.name == "nt":
            self.assertEqual(kw["creationflags"], tracker_web.NO_WINDOW)
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            def boom(*a, **kw):
                raise OSError("no python")
            self.assertFalse(tracker_web.restart_self(popen=boom))
            with open(os.path.join(d, "tracker.log"), encoding="utf-8") as f:
                self.assertIn("page server restart failed", f.read())


class RestartNotifications(unittest.TestCase):
    """A restart hands the notifications already shown to the next run, so none is shown twice (#25)."""

    def setUp(self):
        import tracker_web
        self.w = tracker_web
        self.d = tempfile.mkdtemp()
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.d})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_the_notifier_state_survives_a_restart_once(self):
        state = {"started": 1000.0, "sent": {("s1", 12)}, "first": {("s1", 12): 900.0, ("s2", 34, "asks: Q?"): 990.0},
                 "since": {("s1", 12): (899.5, "approve Bash"), ("s2", 34, "asks: Q?"): (None, "asks: Q?")},
                 "host": {("s1", 12): "", ("s2", 34, "asks: Q?"): "Ubuntu"}, "gone": {}, "fails": {}}
        self.w.save_sent(state)
        got = self.w.load_sent()
        self.assertEqual(got, {k: state[k] for k in ("started", "sent", "first", "since", "host")})
        self.assertEqual(self.w.load_sent(), {})   # read once: the file is gone

    def test_a_question_waiting_for_notify_after_keeps_its_timer(self):
        """Seen 30 s before the restart with notify_after 60: due 30 s after it, not dropped as 'before start'."""
        import datetime as dt
        key, now = ("s2", 34, "asks: Q?"), time.time()
        self.w.save_sent({"started": now - 3600, "sent": set(), "first": {key: now - 30},
                          "since": {key: (None, "asks: Q?")}, "host": {key: ""}})
        state = self.w.load_sent()
        e = {"pid": 34, "since": None, "why": "asks: Q?", "episode": "asks: Q?"}
        self.assertEqual(self.w.notify_due({"s2": e}, now, state, 60), [])
        self.assertEqual([k for k, _ in self.w.notify_due({"s2": e}, now + 31, state, 60)], [key])

    def test_a_bad_hand_over_file_never_stops_the_start(self):
        f = os.path.join(self.d, self.w.NOTIFY_SENT_FILE)
        for body in ('[["s1", [1]]]', '{"sent": [["s1", [1]]], "first": [[["s1", 1], "x"]]}', "{", '{"sent": 5}'):
            with open(f, "w") as fh:
                fh.write(body)
            got = self.w.load_sent()
            self.assertEqual(got.get("sent", set()), set(), body)
            self.assertFalse(os.path.exists(f))

    def test_save_never_raises(self):
        self.w.save_sent({"sent": {("s1", object())}})   # not JSON: logged, not raised
        self.assertIn("cannot keep the notification state", open(os.path.join(self.d, "tracker.log")).read())

    def test_a_page_that_went_away_is_not_an_error(self):
        srv = self.w.Server.__new__(self.w.Server)
        for e, logged in ((ConnectionResetError(), False), (ConnectionAbortedError(), False), (KeyError("x"), True)):
            try:
                raise e
            except Exception:
                srv.handle_error(None, ("127.0.0.1", 1))
            log = os.path.join(self.d, "tracker.log")
            text = open(log).read() if os.path.exists(log) else ""
            self.assertEqual("request error" in text, logged, e)

    def test_an_old_hand_over_file_is_ignored(self):
        self.w.save_sent({"sent": {("s1", 12)}})
        f = os.path.join(self.d, self.w.NOTIFY_SENT_FILE)
        old = time.time() - self.w.NOTIFY_SENT_FRESH - 5
        os.utime(f, (old, old))
        self.assertEqual(self.w.load_sent(), {})
        self.assertFalse(os.path.exists(f))

    def test_a_seeded_key_is_not_notified_again(self):
        import datetime as dt
        state = {"sent": {("s1", 12)}}
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=60)
        blocked = {"s1": {"pid": 12, "since": since, "why": "approve Bash"}}
        self.assertEqual(self.w.notify_due(blocked, time.time(), state, 0), [])


class Notify(unittest.TestCase):
    """Windows notifications for blocked sessions (#15); nothing here shows a real notification."""

    def setUp(self):
        import datetime as dt
        import unittest.mock
        import tracker_web
        self.w, self.dt, self.mock = tracker_web, dt, unittest.mock
        self.home = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home})
        p.start()
        self.addCleanup(p.stop)
        self.w._page_wsl[0] = 0.0
        sch = self.mock.patch.object(self.w, "register_scheme", return_value=False)   # never the real registry
        self.scheme = sch.start()
        self.addCleanup(sch.stop)
        self.addCleanup(self.w._scheme_ok.__setitem__, 0, False)
        if os.name != "nt":   # notify_on() is False off Windows; these tests are about the logic
            on = self.mock.patch.object(self.w, "notify_on", lambda cfg=None: (
                self.w.t.read_config() if cfg is None else cfg).get("notify", True) not in self.w.NOTIFY_OFF)
            on.start()
            self.addCleanup(on.stop)

    def entry(self, since=None, **kw):
        return {"pid": 1, "host": "", "cwd": "C:/p", "name": "n", "why": "approve Bash", "since": since, **kw}

    def at(self, t):
        return self.dt.datetime.fromtimestamp(t, self.dt.timezone.utc)

    def test_due_once_after_the_delay(self):
        st, after = {}, self.w.NOTIFY_AFTER
        b = {"s1": self.entry(self.at(1000))}
        self.assertEqual(self.w.notify_due(b, 1000 + after - 1, st), [])      # answered at once: nothing
        self.assertEqual([k for k, _ in self.w.notify_due(b, 1000 + after, st)], [("s1", 1)])
        self.assertEqual(self.w.notify_due(b, 1000 + after + 100, st), [])     # once per blocking
        moved = {"s1": self.entry(self.at(1500))}                             # status file rewritten, still blocked
        self.assertEqual(self.w.notify_due(moved, 1500 + after, st), [])
        self.assertEqual(self.w.notify_due({}, 3000, st), [])                 # no longer blocked:
        self.assertEqual(self.w.notify_due({}, 3000 + self.w.NOTIFY_FORGET, st), [])   # forgotten after a while
        self.assertEqual((st["first"], st["sent"]), ({}, set()))
        again = {"s1": self.entry(self.at(4000))}                             # blocked again later: a new one
        self.assertEqual(len(self.w.notify_due(again, 4000 + after, st)), 1)

    def test_rewrite_then_glitch_does_not_repeat(self):
        st, after = {}, self.w.NOTIFY_AFTER
        self.assertEqual(len(self.w.notify_due({"s1": self.entry(self.at(1000))}, 1000 + after, st)), 1)
        moved = {"s1": self.entry(self.at(1500))}
        self.assertEqual(self.w.notify_due(moved, 1501, st), [])
        self.assertEqual(self.w.notify_due({}, 1502, st), [])
        self.assertEqual(self.w.notify_due(moved, 1503, st), [])              # same rewrite, not a new prompt

    def test_new_prompt_between_two_looks_is_notified(self):
        st, after = {}, self.w.NOTIFY_AFTER
        self.assertEqual(len(self.w.notify_due({"s1": self.entry(self.at(1000))}, 1000 + after, st)), 1)
        nxt = {"s1": self.entry(self.at(1010), why="approve Write")}           # never seen not blocked
        self.assertEqual(self.w.notify_due(nxt, 1011, st), [])
        self.assertEqual(len(self.w.notify_due(nxt, 1010 + after, st)), 1)

    def test_wsl_keys_stay_while_wsl_is_not_read(self):
        st, after = {}, self.w.NOTIFY_AFTER
        w = {"s1": self.entry(self.at(1000), host="wsl", why="asks: Push?", episode="q")}
        st["started"] = 0
        self.assertEqual(len(self.w.notify_due(w, 1000 + after, st)), 1)
        for t_ in (1100, 1200, 1300):
            self.assertEqual(self.w.notify_due({}, t_, st, wsl_read=False), [])   # page closed
        self.assertEqual(self.w.notify_due(w, 2000, st), [])                    # back: no repeat
        self.assertEqual(self.w.notify_due({}, 2100, st), [])
        self.assertEqual(self.w.notify_due({}, 2100 + self.w.NOTIFY_FORGET, st), [])   # read and gone: forgotten
        self.assertNotIn(("s1", 1, "q"), st["sent"])

    def test_off_then_on_notifies_a_new_prompt_not_the_old_one(self):
        st, after = {}, self.w.NOTIFY_AFTER
        b = {"s1": self.entry(self.at(1000))}
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b), \
                self.mock.patch.object(self.w, "register_app", return_value=False):
            with self.mock.patch.object(self.w, "notify_on", return_value=True):
                self.assertEqual(self.w._notify_once(st, lambda *a: None, now=1000 + after), 1)
            with self.mock.patch.object(self.w, "notify_on", return_value=False):
                self.assertEqual(self.w._notify_once(st, lambda *a: None, now=1100), 0)
            with self.mock.patch.object(self.w, "notify_on", return_value=True):
                self.assertEqual(self.w._notify_once(st, lambda *a: None, now=1200), 0)   # same prompt: none
        b2 = {"s1": self.entry(self.at(1300))}
        st2 = dict(st)
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b2), \
                self.mock.patch.object(self.w, "register_app", return_value=False):
            with self.mock.patch.object(self.w, "notify_on", return_value=False):
                self.w._notify_once(st2, lambda *a: None, now=1300)
            with self.mock.patch.object(self.w, "notify_on", return_value=True):
                self.assertEqual(self.w._notify_once(st2, lambda *a: None, now=1300 + after), 1)  # a new one

    def test_a_glitch_does_not_repeat_and_a_new_prompt_does(self):
        st, after = {}, self.w.NOTIFY_AFTER
        b = {"s1": self.entry(self.at(1000))}
        self.assertEqual(len(self.w.notify_due(b, 1000 + after, st)), 1)
        self.assertEqual(self.w.notify_due({}, 1100, st), [])                 # gone for one look (a locked file)
        self.assertEqual(self.w.notify_due(b, 1101, st), [])                  # back, same status time: no repeat
        self.assertEqual(self.w.notify_due({}, 1200, st), [])                 # answered,
        new = {"s1": self.entry(self.at(1202))}                               # a new prompt 2 s later
        self.assertEqual(self.w.notify_due(new, 1202, st), [])
        self.assertEqual(len(self.w.notify_due(new, 1202 + after, st)), 1)

    def test_each_question_is_its_own_notification(self):
        st, after = {"started": 0}, self.w.NOTIFY_AFTER
        q1 = {"s1": self.entry(self.at(1000), why="asks: Push?", episode="t1")}
        self.assertEqual([k for k, _ in self.w.notify_due(q1, 1000 + after, st)], [("s1", 1, "t1")])
        q2 = {"s1": self.entry(self.at(1002), why="asks: Merge?", episode="t2")}   # answered and asked again
        self.assertEqual([k for k, _ in self.w.notify_due(q2, 1002 + after, st)], [("s1", 1, "t2")])  # between looks
        self.assertEqual(self.w.notify_due(q2, 1100 + after, st), [])

    def test_question_asked_before_the_server_started_gets_none(self):
        st, after = {}, self.w.NOTIFY_AFTER
        self.assertEqual(self.w.notify_due({}, 5000, st), [])                       # server starts at 5000
        old = {"s1": self.entry(self.at(1000), why="asks: Push?", episode="q")}     # asked overnight
        self.assertEqual(self.w.notify_due(old, 6000, st), [])
        prompt = {"s2": self.entry(self.at(1000))}                                  # a prompt still notifies
        self.assertEqual(len(self.w.notify_due(dict(old, **prompt), 6000, st)), 1)
        new = {"s1": self.entry(self.at(7000), why="asks: Merge?", episode="q2")}  # a new question does
        self.assertEqual(len(self.w.notify_due(new, 7000 + after, st)), 1)

    def test_due_without_a_status_time_counts_from_first_seen(self):
        st, after = {}, self.w.NOTIFY_AFTER
        b = {"s1": self.entry(None)}
        self.assertEqual(self.w.notify_due(b, 500, st), [])
        self.assertEqual(self.w.notify_due(b, 500 + after - 1, st), [])
        self.assertEqual(len(self.w.notify_due(b, 500 + after, st)), 1)

    def test_blocked_before_the_server_started_is_due_at_once(self):
        b = {"s1": self.entry(self.at(1000))}
        self.assertEqual(len(self.w.notify_due(b, 5000, {})), 1)

    def test_once_sends_with_name_reason_and_folder(self):
        sent = []
        b = {"s1": self.entry(self.at(0), host="wsl", cwd="/home/u/p")}
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b) as nyou, \
                self.mock.patch.object(self.w, "register_app", return_value=False) as reg:
            self.assertEqual(self.w._notify_once({}, lambda *a: sent.append(a)), 1)
        self.assertEqual(sent, [("\u270b n", "approve Bash", "WSL /home/u/p", "s1")])
        self.assertEqual(nyou.call_args.kwargs, {"wsl": None})   # the page's WSL box was not ticked lately
        reg.assert_called_once()

    def test_notify_after_setting(self):
        for cfg, want in (({}, 5), ({"notify_after": 0}, 0), ({"notify_after": 2.5}, 2.5), ({"notify_after": 60}, 60),
                          ({"notify_after": -1}, 5), ({"notify_after": "3"}, 5), ({"notify_after": True}, 5),
                          ({"notify_after": 99999}, 5)):
            self.assertEqual(self.w.notify_after(cfg), want, cfg)
        b = {"s1": self.entry(self.at(1000))}
        self.assertEqual(self.w.notify_due(b, 1000, {}, after=0)[0][0], ("s1", 1))   # 0: at the first look
        with open(os.path.join(self.home, "tracker-config.json"), "w") as f:
            json.dump({"notify_after": 30}, f)
        sent = []
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b), \
                self.mock.patch.object(self.w, "notify_on", return_value=True), \
                self.mock.patch.object(self.w, "register_app", return_value=False):
            st = {}
            self.assertEqual(self.w._notify_once(st, lambda *a: sent.append(a), now=1029), 0)
            self.assertEqual(self.w._notify_once(st, lambda *a: sent.append(a), now=1030), 1)

    def test_one_failed_notification_does_not_stop_the_others_and_is_retried(self):
        sent, after = [], self.w.NOTIFY_RETRY      # a retry waits NOTIFY_RETRY, however short notify_after is
        b = {"s1": self.entry(self.at(0), name="a"), "s2": self.entry(self.at(0), name="b", pid=2)}

        def send(title, line2, attribution, tag):
            if tag == "s1":
                raise OSError("notify.ps1 timed out")
            sent.append(tag)
        st = {}
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b), \
                self.mock.patch.object(self.w, "register_app", return_value=False):
            self.assertEqual(self.w._notify_once(st, send, now=1000), 1)
            self.assertEqual(sent, ["s2"])
            self.assertEqual(self.w._notify_once(st, send, now=1000 + after - 1), 0)   # waits before a retry
            for k in range(self.w.NOTIFY_TRIES):
                self.w._notify_once(st, send, now=1000 + after * (k + 1))
            self.assertEqual(st["fails"][("s1", 1)], self.w.NOTIFY_TRIES)
            self.assertEqual(self.w._notify_once(st, send, now=1000 + after * 10), 0)   # gave up
        self.assertEqual(sent, ["s2"])
        with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertEqual((log.count("will retry"), log.count("giving up")), (self.w.NOTIFY_TRIES - 1, 1))

    def test_wsl_is_read_only_while_the_page_has_its_box_ticked(self):
        with open(os.path.join(self.home, "tracker-wsl.json"), "w") as f:
            json.dump({"distro": "Ubuntu", "user": "u"}, f)
        self.w._page_wsl[0] = time.time()
        with self.mock.patch.object(self.w.t, "needs_you", return_value={}) as nyou:
            self.w._notify_once({}, lambda *a: None)
        self.assertEqual(nyou.call_args.kwargs["wsl"]["distro"], "Ubuntu")
        self.w._page_wsl[0] = time.time() - self.w.PAGE_WSL_FRESH - 1
        with self.mock.patch.object(self.w.t, "needs_you", return_value={}) as nyou:
            self.w._notify_once({}, lambda *a: None)
        self.assertIsNone(nyou.call_args.kwargs["wsl"])

    def test_off_in_the_config_reads_nothing_and_keeps_what_was_shown(self):
        with open(os.path.join(self.home, "tracker-config.json"), "w") as f:
            json.dump({"notify": False}, f)
        st = {"sent": {("s1", 1)}}
        with self.mock.patch.object(self.w.t, "needs_you") as nyou:
            self.assertEqual(self.w._notify_once(st, lambda *a: None), 0)
        nyou.assert_not_called()
        self.assertEqual(st, {"sent": {("s1", 1)}})   # on again: no repeat for prompts already notified
        if os.name == "nt":
            for off in (False, 0, "false", " OFF ", "no", "0"):
                self.assertFalse(self.w.notify_on({"notify": off}), off)
            for on in (True, None, "yes", 1):
                self.assertTrue(self.w.notify_on({"notify": on}), on)
            self.assertTrue(self.w.notify_on({}))

    def test_registry_failure_is_logged_retried_and_the_notification_still_sent(self):
        sent = []
        b = {"s1": self.entry(self.at(0)), "s2": self.entry(self.at(0), pid=2)}
        st = {}
        with self.mock.patch.object(self.w.t, "needs_you", return_value={"s1": b["s1"]}), \
                self.mock.patch.object(self.w, "register_app", side_effect=OSError("denied")):
            self.w._notify_once(st, lambda *a: sent.append(a))
        self.assertEqual(len(sent), 1)
        self.assertFalse(st.get("registered"))
        with self.mock.patch.object(self.w.t, "needs_you", return_value=b), \
                self.mock.patch.object(self.w, "register_app", return_value=True) as reg:
            self.w._notify_once(st, lambda *a: sent.append(a))
        reg.assert_called_once()                       # tried again with the next notification
        self.assertTrue(st["registered"])
        self.assertEqual(self.scheme.call_count, 2)    # the scheme is checked with each due notification
        with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
            self.assertIn("cannot register the app name", f.read())

    def test_toast_passes_text_in_the_environment_only(self):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, "shown", "")
        self.w.toast("a\nb\x07" + "x" * 300, "body; $(evil)", "C:\\p\n" + "y" * 300, "s1", run=run)
        argv, kw = calls[0]
        self.assertTrue(argv[0].lower().endswith(os.path.join("windowspowershell", "v1.0", "powershell.exe")))
        self.assertEqual(argv[-2], "-EncodedCommand")                     # not -File: no execution policy
        import base64
        with open(os.path.join(ROOT, "notify.ps1"), encoding="utf-8-sig") as f:
            self.assertEqual(base64.b64decode(argv[-1]).decode("utf-16-le"), f.read())
        self.assertNotIn("ExecutionPolicy", argv)
        self.assertNotIn("evil", " ".join(argv))
        env = kw["env"]
        self.assertEqual(env["CT_BODY"], "body; $(evil)")
        self.assertTrue(env["CT_ATTR"].startswith("C:\\p y") and len(env["CT_ATTR"]) == 120)
        self.assertTrue(env["CT_TITLE"].startswith("a b x") and len(env["CT_TITLE"]) == 120)
        self.assertEqual((env["CT_APP"], env["CT_TAG"]), (self.w.APP_ID, "s1"))
        self.assertEqual(kw["creationflags"], self.w.NO_WINDOW)
        self.assertEqual(env["CT_URL"], f"http://127.0.0.1:{self.w.PORT}/")   # scheme not registered
        self.w._scheme_ok[0] = True
        self.w.toast("t", "b", "a", "s1", run=run)
        self.assertEqual(calls[1][1]["env"]["CT_URL"], "claude-tracker:open")   # registered: no browser tab

    def test_toast_text_prompt(self):
        self.assertEqual(self.w.toast_text(self.entry(episode=None)), ("\u270b n", "approve Bash", "C:/p"))
        self.assertEqual(self.w.toast_text(self.entry(host="wsl", cwd="/home/u/p")),
                         ("\u270b n", "approve Bash", "WSL /home/u/p"))
        self.assertEqual(self.w.toast_text(self.entry(why="")), ("\u270b n", "waiting for you", "C:/p"))

    def test_toast_text_question_uses_the_full_question_without_markdown(self):
        full = "**Question:** who enables `notify`\n\nfor [the team](https://x.y/z)? *really* 2*3*4"
        e = self.entry(why="asks: **Question:** who enables `no\u2026", episode="asks: " + full)
        self.assertEqual(self.w.toast_text(e),
                         ("\u2753 n", "Question: who enables notify for the team? really 2*3*4", "C:/p"))
        e = self.entry(host="wsl", cwd="/home/u/p", episode="# Shall I push?")   # no "asks: " prefix
        self.assertEqual(self.w.toast_text(e), ("\u2753 n", "Shall I push?", "WSL /home/u/p"))
        e = self.entry(why="asks: ", episode="asks: \n\n")                        # nothing left
        self.assertEqual(self.w.toast_text(e)[1], "asks you something")
        for raw, want in (("Delete `*.log`,`*.tmp`?", "Delete *.log,*.tmp?"),     # code is kept as written
                          ("Edit `__main__` and __init__.py?", "Edit __main__ and __init__.py?"),
                          ("Use **kwargs here, 2**3?", "Use **kwargs here, 2**3?"),   # not pairs
                          ("Delete *.log,*.tmp?", "Delete *.log,*.tmp?"),
                          ("A ***big*** ~~old~~ one?", "A big old one?"),
                          ("See [Foo](https://e.org/wiki/Foo_(bar))?", "See Foo?"),
                          ("> quoted\n## head?", "quoted head?")):
            self.assertEqual(self.w.toast_text(self.entry(episode="asks: " + raw))[1], want, raw)

    def test_toast_text_keeps_the_end_of_a_long_folder(self):
        cwd = "C:\\" + "\\".join(["folder%02d" % i for i in range(20)]) + "\\my-project"
        where = self.w.toast_text(self.entry(cwd=cwd))[2]
        self.assertEqual(len(where), 120)
        self.assertTrue(where.startswith("\u2026") and where.endswith("\\my-project"), where)
        where = self.w.toast_text(self.entry(cwd="/" + cwd, host="wsl"))[2]
        self.assertEqual(len(where), 120)
        self.assertTrue(where.startswith("WSL \u2026") and where.endswith("\\my-project"), where)

    def test_toast_text_cuts_a_long_question_at_a_word(self):
        words = " ".join(["word%02d" % i for i in range(40)]) + "?"
        line2 = self.w.toast_text(self.entry(why="asks: x", episode="asks: " + words))[1]
        self.assertLessEqual(len(line2), 120)
        self.assertTrue(line2.endswith("\u2026"))
        self.assertTrue(words.startswith(line2[:-1] + " "), line2)               # ends at a whole word
        long = "x" * 300                                                          # one word: cut inside it
        self.assertEqual(self.w.toast_text(self.entry(episode="asks: " + long))[1], "x" * 119 + "\u2026")
        short = "Ship it?"
        self.assertEqual(self.w.toast_text(self.entry(episode="asks: " + short))[1], short)

    def test_toast_passes_the_icon_as_a_file_uri(self):
        calls = []

        def run(argv, **kw):
            calls.append(kw["env"])
            return subprocess.CompletedProcess(argv, 0, "shown", "")
        with self.mock.patch.dict(os.environ, {"CT_ICON": "file:///inherited.png"}):
            self.w.toast("t", "b", "a", "s1", run=run)
        png = os.path.join(self.home, "toast-icon.png")
        with open(png, "rb") as f:
            self.assertEqual(f.read(), self.w.icon_png(64))
        import pathlib
        self.assertEqual(calls[0]["CT_ICON"], pathlib.Path(png).as_uri())
        with open(png, "wb") as f:                     # a changed file is written again
            f.write(b"old")
        self.w.toast("t", "b", "a", "s1", run=run)
        with open(png, "rb") as f:
            self.assertEqual(f.read(), self.w.icon_png(64))
        self.addCleanup(self.w._icon_failed.__setitem__, 0, False)
        with self.mock.patch("builtins.open", side_effect=PermissionError("denied")), \
                self.mock.patch.object(self.w.t, "log") as log:
            self.assertIsNone(self.w.toast_icon())
            self.assertIsNone(self.w.toast_icon())
        self.assertIn("without the icon", log.call_args.args[0])
        self.assertEqual(log.call_count, 1)                       # logged once per server run
        real = open

        def unreadable(f, mode="r", *a, **kw):                    # a read error alone: written again, icon kept
            if mode == "rb":
                raise PermissionError("denied")
            return real(f, mode, *a, **kw)
        with self.mock.patch("builtins.open", unreadable):
            self.assertEqual(self.w.toast_icon(), pathlib.Path(png).as_uri())
        with self.mock.patch.object(self.w, "toast_icon", return_value=None), \
                self.mock.patch.dict(os.environ, {"CT_ICON": "file:///inherited.png"}):
            self.w.toast("t", "b", "a", "s1", run=run)
        self.assertNotIn("CT_ICON", calls[-1])          # not written: no icon, nothing inherited

    def test_toast_failure_raises(self):
        fail = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "error: blocked", "")   # noqa: E731
        with self.assertRaisesRegex(OSError, "blocked"):
            self.w.toast("t", "b", "a", "s", run=fail)

        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 30)
        with self.assertRaisesRegex(OSError, "timed out"):
            self.w.toast("t", "b", "a", "s", run=slow)

    def test_notifier_logs_a_repeated_error_once_and_keeps_going(self):
        import threading
        stop, n = threading.Event(), []

        def boom(state):
            n.append(1)
            if len(n) >= 4:
                stop.set()
            raise ValueError("bad")
        with self.mock.patch.object(self.w, "_notify_once", boom):
            self.w.notifier(stop, look=0)
        self.assertEqual(len(n), 4)
        with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
            self.assertEqual(f.read().count("notifications: ValueError"), 1)

    def test_icon_is_a_valid_png(self):
        import struct
        import zlib
        png = self.w.icon_png(192)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", png[16:24]), (192, 192))
        n = struct.unpack(">I", png[33:37])[0]
        self.assertEqual(png[37:41], b"IDAT")
        self.assertEqual(len(zlib.decompress(png[41:41 + n])), 192 * (1 + 192 * 3))


class OpenApp(unittest.TestCase):
    """#17: a notification click starts the installed app's shortcut through the claude-tracker: scheme."""

    def setUp(self):
        import unittest.mock
        import tracker_web
        self.w, self.mock = tracker_web, unittest.mock
        self.home = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.w._scheme_ok.__setitem__, 0, False)
        self.chrome = os.path.join(self.home, self.w.START_MENU[0], "Claude sessions.lnk")
        self.edge = os.path.join(self.home, self.w.START_MENU[1], "Claude sessions.lnk")

    def lnk(self, path, data=b"x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def log(self):
        try:
            with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def find(self, kinds, default=None):
        return self.w.find_app(read=lambda p: (True, kinds[p]), default=lambda: default, appdata=self.home)

    def test_found_runs_that_shortcut(self):
        self.lnk(self.chrome)
        self.assertEqual(self.find({self.chrome: "chrome"}), self.chrome)
        started = []
        self.assertIn("Started", self.w.open_app(start=started.append, find=lambda: self.chrome,
                                                 running=lambda: self.fail("no browser"), browse=self.fail))
        self.assertEqual(started, [self.chrome])

    def test_none_opens_the_http_url(self):
        self.assertIsNone(self.find({}))
        opened = []
        self.w.open_app(start=self.fail, find=lambda: None, running=lambda: True, browse=opened.append)
        self.assertEqual(opened, [f"http://127.0.0.1:{self.w.PORT}/"])
        self.assertIsNone(self.w.open_app(start=self.fail, find=lambda: None, running=lambda: False,
                                          browse=self.fail))
        self.assertIn("notifications: open-app: server not running", self.log())

    def test_a_shortcut_that_fails_to_start_opens_the_page(self):
        def broken(p):
            raise FileNotFoundError(2, "chrome_proxy.exe missing")
        opened = []
        self.assertIn("Opened", self.w.open_app(start=broken, find=lambda: self.chrome, running=lambda: True,
                                                browse=opened.append))
        self.assertEqual(opened, [f"http://127.0.0.1:{self.w.PORT}/"])
        self.assertIn("open-app: cannot start", self.log())

    # ---- serve shows the app, not a tab (#24)

    def test_show_page_starts_the_app_and_never_asks_the_server(self):
        started = []
        with self.mock.patch.object(self.w, "already_running", side_effect=AssertionError("asked")):
            self.assertEqual(self.w.show_page("http://x/", find=lambda: self.chrome, start=started.append,
                                              browse=self.fail, port=self.w.DEFAULT_PORT), "app")
        self.assertEqual(started, [self.chrome])

    def test_show_page_on_another_port_opens_the_browser(self):
        """The app always loads the default port it was installed from."""
        opened = []
        self.assertEqual(self.w.show_page("http://x/", find=self.fail, start=self.fail, browse=opened.append,
                                          port=48000), "browser")
        self.assertEqual(opened, ["http://x/"])

    def test_show_page_never_raises(self):
        def boom(*a):
            raise RuntimeError("boom")
        self.assertEqual(self.w.show_page("http://x/", find=boom, start=self.fail, browse=boom,
                                          port=self.w.DEFAULT_PORT), "browser")
        self.assertIn("serve: cannot look for the app", self.log())
        self.assertIn("serve: cannot open the browser", self.log())

    def test_show_page_without_the_app_opens_the_browser(self):
        opened = []
        self.w.show_page("http://x/", find=lambda: None, start=self.fail, browse=opened.append,
                         port=self.w.DEFAULT_PORT)
        self.assertEqual(opened, ["http://x/"])

    def test_show_page_with_a_broken_shortcut_opens_the_browser_and_logs(self):
        def broken(p):
            raise FileNotFoundError(2, "chrome_proxy.exe missing")
        opened = []
        self.w.show_page("http://x/", find=lambda: self.chrome, start=broken, browse=opened.append,
                         port=self.w.DEFAULT_PORT)
        self.assertEqual(opened, ["http://x/"])
        self.assertIn("serve: cannot start", self.log())

    def test_serve_already_running_shows_the_page_unless_no_browser(self):
        shown = []
        with self.mock.patch.object(self.w, "already_running", return_value=True), \
                self.mock.patch.object(self.w, "show_page", side_effect=shown.append), \
                self.mock.patch.object(self.w.webbrowser, "open", side_effect=AssertionError("tab")):
            self.assertEqual(self.w._serve(["--no-browser"]), 0)
            self.assertEqual(shown, [])
            self.assertEqual(self.w._serve([]), 0)
        self.assertEqual(shown, [f"http://127.0.0.1:{self.w.PORT}/"])

    def test_serve_starting_shows_the_page_unless_no_browser(self):
        class Stub:
            def __init__(self, *a):
                pass

            def serve_forever(self):
                pass

            def server_close(self):
                pass
        for args, want in ((["--no-browser"], 0), ([], 1)):
            shown = []
            with self.mock.patch.object(self.w, "already_running", return_value=False), \
                    self.mock.patch.object(self.w, "Server", Stub), \
                    self.mock.patch.object(self.w, "notifier"), \
                    self.mock.patch.object(self.w, "sweep_temp"), \
                    self.mock.patch.object(self.w, "show_page", side_effect=shown.append), \
                    self.mock.patch.object(self.w.webbrowser, "open", side_effect=AssertionError("tab")):
                self.assertEqual(self.w._serve(args), 0)
            self.assertEqual(len(shown), want, args)

    def test_open_app_command_with_no_app_and_no_server_exits_1(self):
        import tracker
        with self.mock.patch.object(self.w, "open_app", return_value=None), \
                self.mock.patch.object(self.w, "already_running", side_effect=AssertionError("checked twice")):
            self.assertEqual(tracker.main(["open-app"]), 1)

    def test_a_shortcut_left_after_the_app_was_uninstalled_is_not_the_app(self):
        app_id = "nklkljnnlhnllmgbebddkpplohopbgoj"
        args = f'--profile-directory="Profile 2" --app-id={app_id}'.encode("utf-16-le")
        self.lnk(self.chrome, b"\x00junk" + args + b"\x00\x00")
        local = os.path.join(self.home, "local")
        resources = os.path.join(local, "Google", "Chrome", "User Data", "Profile 2", "Web Applications",
                                 "Manifest Resources")
        os.makedirs(resources)
        self.assertFalse(self.w.app_installed(self.chrome, "chrome", local=local))   # uninstalled: no folder
        self.assertIsNone(self.w.find_app(read=lambda p: (True, "chrome"), appdata=self.home,
                                          installed=lambda p, b: self.w.app_installed(p, b, local=local)))
        self.assertIn("is left over", self.log())
        os.makedirs(os.path.join(resources, app_id))
        self.assertTrue(self.w.app_installed(self.chrome, "chrome", local=local))
        self.assertEqual(self.w.find_app(read=lambda p: (True, "chrome"), appdata=self.home,
                                         installed=lambda p, b: self.w.app_installed(p, b, local=local)), self.chrome)
        # cannot tell (no app id in the file, or no browser data folder): the shortcut is tried as before
        self.lnk(self.edge, b"no app id here")
        self.assertTrue(self.w.app_installed(self.edge, "edge", local=local))
        self.assertTrue(self.w.app_installed(self.chrome, "edge", local=local))

    def test_a_shortcut_without_app_id_is_not_the_app(self):
        self.lnk(self.chrome)
        self.assertIsNone(self.w.find_app(read=lambda p: (False, "chrome"), appdata=self.home))

    def test_both_uses_the_default_browser(self):
        self.lnk(self.chrome)
        self.lnk(self.edge)
        kinds = {self.chrome: "chrome", self.edge: "edge"}
        self.assertEqual(self.find(kinds, "edge"), self.edge)
        self.assertEqual(self.find(kinds, "chrome"), self.chrome)

    def test_both_with_the_default_unknown_uses_chrome(self):
        self.lnk(self.chrome)
        self.lnk(self.edge)
        self.assertEqual(self.find({self.chrome: "chrome", self.edge: "edge"}, None), self.chrome)

    def test_read_shortcut_finds_app_id_and_browser_in_ansi_and_utf16(self):
        target = b"C:\\Program Files\\Google\\Chrome\\Application\\chrome_proxy.exe\0"
        args = " --profile-directory=Default --app-id=abc".encode("utf-16-le")
        for pad in (b"", b"\0"):                       # UTF-16 at an even and an odd offset
            self.lnk(self.chrome, b"L\0\0\0" + target + pad + args)
            self.assertEqual(self.w.read_shortcut(self.chrome), (True, "chrome"))
        self.lnk(self.edge, b"L" + "C:\\x\\Microsoft\\Edge\\Application\\msedge_proxy.exe".encode("utf-16-le"))
        self.assertEqual(self.w.read_shortcut(self.edge), (False, "edge"))
        self.assertEqual(self.w.read_shortcut(os.path.join(self.home, "missing.lnk")), (False, None))

    def test_scheme_command_needs_pythonw_and_takes_no_input(self):
        d = os.path.join(self.home, "py")
        os.makedirs(d)
        self.assertIsNone(self.w.scheme_command(os.path.join(d, "python.exe")))
        self.lnk(os.path.join(d, "pythonw.exe"))
        cmd = self.w.scheme_command(os.path.join(d, "python.exe"))
        self.assertTrue(cmd.startswith(f'"{os.path.join(d, "pythonw.exe")}" "'))
        self.assertTrue(cmd.endswith('tracker.py" open-app'))
        self.assertNotIn("%1", cmd)

    def test_register_scheme_without_pythonw_is_logged(self):
        with self.mock.patch.object(self.w, "scheme_command", return_value=None):
            self.assertFalse(self.w.register_scheme())
        self.assertIn("notifications: no pythonw.exe, scheme not registered", self.log())
        self.assertFalse(self.w._scheme_ok[0])

    def fake_winreg(self, keys, fail=False):
        """A dict-backed winreg: keys {subkey: {value name: data}}."""
        import types

        class Key:
            def __init__(self, sub):
                self.sub = sub

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def open_key(root, sub):
            if sub not in keys:
                raise FileNotFoundError(sub)
            return Key(sub)

        def create_key(root, sub):
            if fail:
                raise PermissionError("denied")
            keys.setdefault(sub, {})
            return Key(sub)

        def query(k, name):
            if name not in keys[k.sub]:
                raise FileNotFoundError(name)
            return keys[k.sub][name], 1

        def set_value(k, name, _r, _t, data):
            keys[k.sub][name] = data
        return types.SimpleNamespace(HKEY_CURRENT_USER=0, REG_SZ=1, OpenKey=open_key, CreateKey=create_key,
                                     QueryValueEx=query, SetValueEx=set_value)

    def register(self, keys, cmd="CMD", fail=False):
        with self.mock.patch.dict(sys.modules, {"winreg": self.fake_winreg(keys, fail)}):
            return self.w.register_scheme(cmd)

    def test_register_scheme_missing_same_differs_and_failure(self):
        base = "Software\\Classes\\claude-tracker"
        keys = {}
        self.assertTrue(self.register(keys))                                  # missing: written
        self.assertEqual(keys[base]["URL Protocol"], "")
        self.assertEqual(keys[base + "\\shell\\open\\command"][""], "CMD")
        self.assertTrue(self.w._scheme_ok[0])
        self.assertEqual(self.log().count("registered the URL scheme"), 1)
        self.assertTrue(self.register(keys))                                  # same: not written again
        self.assertEqual(self.log().count("registered the URL scheme"), 1)
        self.assertTrue(self.register(keys, "NEW"))                           # differs: rewritten
        keys[base][""] = "old name"
        self.assertTrue(self.register(keys, "NEW"))                           # description differs: rewritten
        self.assertEqual(keys[base][""], "URL:Claude sessions")
        self.assertEqual(keys[base + "\\shell\\open\\command"][""], "NEW")
        self.assertFalse(self.register({}, fail=True))                        # failure: logged, flag off
        self.assertFalse(self.w._scheme_ok[0])
        self.assertIn("cannot register the URL scheme", self.log())

    def test_open_app_command_logs_errors_under_pythonw(self):
        import tracker
        with self.mock.patch.object(self.w, "open_app", side_effect=OSError("boom")):
            self.assertEqual(tracker.main(["open-app"]), 1)
        self.assertIn("notifications: open-app: OSError('boom')", self.log())


if __name__ == "__main__":
    unittest.main()


class ReleaseReviewFixes(unittest.TestCase):
    """The v1.6.0 release review: restart with an open diff, a custom port, the scheme log."""

    def setUp(self):
        import importlib
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        patcher = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.d})
        patcher.start()
        self.addCleanup(patcher.stop)
        import tracker_web
        self.w = tracker_web

    def test_open_app_on_another_port_never_starts_the_app(self):
        opened = []
        with unittest.mock.patch.object(self.w, "PORT", self.w.DEFAULT_PORT + 7):
            self.w.open_app(start=lambda p: self.fail("app started"), find=lambda: "x.lnk", running=lambda: True,
                            browse=opened.append)
        self.assertEqual(opened, [f"http://127.0.0.1:{self.w.DEFAULT_PORT + 7}/"])

    def test_toast_on_another_port_opens_the_http_url(self):
        seen = {}

        def run(argv, env=None, **kw):
            seen.update(env)
            return subprocess.CompletedProcess(argv, 0, "shown", "")
        with unittest.mock.patch.object(self.w, "PORT", self.w.DEFAULT_PORT + 7), \
                unittest.mock.patch.object(self.w, "_scheme_ok", [True]), \
                unittest.mock.patch.object(self.w, "toast_icon", return_value=None):
            self.w.toast("t", "l", "a", "tag", run=run)
        self.assertEqual(seen["CT_URL"], f"http://127.0.0.1:{self.w.DEFAULT_PORT + 7}/")

    def test_a_scheme_failure_is_logged_once(self):
        with unittest.mock.patch.object(self.w, "_scheme_failed", [None]):
            for _ in range(3):
                self.assertFalse(self.w.register_scheme(command=""))
        with open(os.path.join(self.d, "tracker.log"), encoding="utf-8") as f:
            self.assertEqual(f.read().count("no pythonw.exe"), 1)

    def test_restart_is_refused_while_a_diff_is_open(self):
        port = free_port()
        srv = self.w.Server(("127.0.0.1", port), self.w.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/restart", data=b"", method="POST",
                                     headers={"X-Tracker-Token": self.w.TOKEN, "Host": f"127.0.0.1:{port}"})
        with unittest.mock.patch.dict(self.w._runs, {"c:/repo": None}), unittest.mock.patch.object(self.w, "PORT", port):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 409)
        self.assertIn("close the open diff viewer", cm.exception.read().decode())
        self.assertFalse(getattr(srv, "restart", False))
