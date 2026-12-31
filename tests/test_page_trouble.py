"""The sessions page reports its own freezes and errors to tracker.log (POST /api/page-trouble), and the page server
notes a visible page that stopped asking. Run: python -m unittest discover -s tests -p "test_page_trouble.py"

Clocks and the worker's world are made up: no test waits for a freeze."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import io
import json
import os
import re
import sys
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_web as web  # noqa: E402
from test_page_settings import NODE, page_text, run_page  # noqa: E402

FROZE = "page: froze for 14 s so far while drawing the list (the server is fine: this was the page)"
SILENT = ("page: an open page stopped asking 3 minutes ago without being closed: the browser froze or was ended, "
          "or the computer slept")


def body(kind, page="abc123", **more):
    return dict(more, kind=kind, page=page)


class Watch(unittest.TestCase):
    def setUp(self):
        self.now, self.lines = [1000.0], []
        self.watch = web.PageWatch(clock=lambda: self.now[0], log=self.lines.append)

    def pass_(self, seconds):
        """The server loop runs through `seconds`."""
        for _ in range(int(seconds // 5)):
            self.now[0] += 5
            self.watch.check()

    def test_the_lines(self):
        for b in (body("froze", seconds=14, step="draw"), body("again", seconds=23),
                  body("error", type="TypeError", line=1204, col=17)):
            self.assertTrue(self.watch.report(b))
        self.assertEqual(self.lines, [FROZE, "page: answers again after 23 s", "page: error TypeError at 1204:17"])

    def test_hostile_bodies_write_nothing(self):
        bad = [None, [], "x", {}, body("rm -rf"), body("froze", seconds=14, step="C:/Users/someone"),
               body("froze", seconds="14", step="draw"), body("froze", seconds=True, step="draw"),
               body("froze", seconds=-1, step="draw"), body("froze", seconds=10 ** 30, step="draw"),
               body("again", seconds=float("nan")), body("again", seconds=1.5),
               body("error", type="secret name", line=1, col=1), body("error", type="TypeError", line="1\n", col=1),
               body("error", type=["TypeError"], line=1, col=1), body(["froze"], seconds=14, step="draw"),
               body("froze", seconds=14, step=["draw"]), body("again", page="../x", seconds=1),
               body("again", page=7, seconds=1), {"kind": "again", "seconds": 1}]
        for b in bad:
            self.assertFalse(self.watch.report(b), b)
        self.assertEqual(self.lines, [])

    def test_extra_fields_never_reach_the_log(self):
        self.watch.report(body("again", seconds=3, message="a private name"))
        self.assertEqual(self.lines, ["page: answers again after 3 s"])

    def test_five_lines_a_minute_then_one_that_says_so(self):
        for n in range(12):
            self.watch.report(body("again", seconds=n))
        self.assertEqual(self.lines[5:], ["page: more left out"])
        self.now[0] += 61
        self.watch.report(body("again", seconds=99))
        self.assertEqual(self.lines[-1], "page: answers again after 99 s")

    def test_a_silent_visible_page_once(self):
        self.watch.asked("abc123 v")
        self.pass_(175)
        self.assertEqual(self.lines, [])
        self.pass_(10)
        self.assertEqual(self.lines, [SILENT])
        self.watch.asked("abc123 v")   # it came back, and went again
        self.pass_(600)
        self.assertEqual(self.lines, [SILENT])

    def test_a_page_that_keeps_asking_is_not_silent_and_pages_do_not_mix(self):
        self.watch.asked("one v")
        self.watch.asked("two v")
        for _ in range(8):
            self.pass_(60)
            self.watch.asked("one v")
        self.assertEqual(self.lines, [SILENT])

    def test_hidden_closed_and_box_open_are_not_silent(self):
        self.watch.asked("tab h")
        self.watch.asked("hid v")
        self.watch.report(body("hidden", page="hid"))
        self.watch.asked("shut v")
        self.watch.report(body("bye", page="shut"))
        self.watch.asked("shut v")   # a poll that was still on its way
        self.pass_(600)
        self.assertEqual(self.lines, [])
        self.watch.asked("hid v")    # shown again, then silent
        self.pass_(200)
        self.assertEqual(self.lines, [SILENT])

    def test_a_page_waiting_for_the_server_is_not_silent(self):
        with self.watch.asking("abc123 v"):
            self.pass_(600)   # the server takes 10 minutes to answer: its fault, not the page's
        self.assertEqual(self.lines, [])
        self.pass_(175)       # counted from the answer
        self.assertEqual(self.lines, [])
        self.pass_(10)
        self.assertEqual(self.lines, [SILENT])

    def test_hidden_or_closed_while_waiting_stays_so_and_a_failed_answer_ends_the_wait(self):
        with self.watch.asking("hid v"):
            self.watch.report(body("hidden", page="hid"))
        with self.watch.asking("shut v"):
            self.watch.report(body("bye", page="shut"))
        with self.assertRaises(OSError), self.watch.asking("cut v"):
            raise OSError
        self.pass_(600)
        self.assertEqual(self.lines, [SILENT])
        self.assertEqual(self.watch.busy, {})

    def test_after_the_computer_slept_it_is_quiet(self):
        self.watch.asked("abc123 v")
        self.now[0] += 3600
        self.watch.check()
        self.pass_(600)
        self.assertEqual(self.lines, [])

    def test_a_clock_set_back_is_quiet_too(self):
        self.watch.asked("abc123 v")
        self.now[0] -= 3600
        self.watch.check()
        self.pass_(4000)
        self.assertEqual(self.lines, [])

    def test_odd_headers_and_many_pages(self):
        for header in (None, "", "x", "a b c", "A v", "abc x", "x" * 40 + " v"):
            self.watch.asked(header)
        self.assertEqual(len(self.watch.pages), 0)
        for n in range(500):
            self.watch.asked(f"p{n} v")
            self.watch.report(body("bye", page=f"q{n}"))
        self.assertLessEqual(len(self.watch.pages), web.PAGE_KEPT)
        self.assertLessEqual(len(self.watch.gone), 200)
        self.pass_(200)
        self.assertEqual(self.lines, ["page: more left out" if i == 5 else SILENT for i in range(6)])


class Route(unittest.TestCase):
    def setUp(self):
        self.server = web.Server(("127.0.0.1", 0), web.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.lines = []
        for p in (unittest.mock.patch.object(web, "PORT", self.port),
                  unittest.mock.patch.object(t, "log", self.lines.append)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, path, data=None, headers=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers or {})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=20) as got:
                return got.status
        except urllib.error.HTTPError as e:
            return e.code

    def post(self, b, token=None, **headers):
        raw = b if isinstance(b, bytes) else json.dumps(b).encode()
        return self.call("/api/page-trouble", raw, dict({"X-Tracker-Token": token or web.TOKEN}, **headers))

    def test_a_report_is_logged_and_changes_nothing_listed(self):
        before = self.server.changed
        self.assertEqual(self.post(body("froze", seconds=14, step="draw")), 200)
        self.assertEqual(self.lines, [FROZE])
        self.assertEqual(self.server.changed, before, "no new list build because of it")

    def test_refused_without_the_token_or_with_another_host(self):
        self.assertEqual(self.post(body("again", seconds=1), token="nope"), 403)
        self.assertEqual(self.post(body("again", seconds=1), Host="evil.example"), 403)
        self.assertEqual(self.lines, [])

    def test_refused_from_the_network_also_on_a_hub(self):
        for hub in (False, True):
            with unittest.mock.patch.object(web.th, "is_network", lambda ip: True), \
                    unittest.mock.patch.object(web, "HUB_ON", hub):
                self.assertEqual(self.post(body("again", seconds=1)), 403)
        self.assertEqual(self.lines, [])

    def test_a_held_list_counts_as_asking(self):
        seen = []

        def build(*a):
            seen.append(dict(self.server.pagewatch.busy))
            return {"generated": "1"}
        with unittest.mock.patch.object(web, "page_list", build):
            self.call("/api/sessions?wsl=0", headers={"X-Tracker-Page": "abc123 v", "X-Tracker-Token": web.TOKEN})
        self.assertEqual(seen, [{"abc123": 1}])

    def test_bad_bodies(self):
        for raw in (b"", b"nonsense", b"[" * 9000, b'{"kind":"again","page":"a","seconds":1e999}'):
            self.assertEqual(self.post(raw), 400, raw[:20])
        self.assertEqual(self.lines, [])

    def test_the_status_poll_names_its_page_only_with_the_token(self):
        page = {"X-Tracker-Page": "abc123 v"}
        self.call("/api/status?wsl=0", headers=page)
        self.assertEqual(self.server.pagewatch.pages, {})
        self.call("/api/status?wsl=0", headers=dict(page, **{"X-Tracker-Token": web.TOKEN}))
        self.assertEqual(list(self.server.pagewatch.pages), ["abc123"])

    def test_the_server_loop_looks(self):
        looked = threading.Event()
        self.server.pagewatch.check = looked.set
        self.assertTrue(looked.wait(5))


class Selftest(unittest.TestCase):
    def write(self, lines):
        os.makedirs(os.path.dirname(t.path("tracker.log")), exist_ok=True)
        with open(t.path("tracker.log"), "w", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in lines))
        self.addCleanup(lambda: os.path.exists(t.path("tracker.log")) and os.remove(t.path("tracker.log")))

    def test_the_newest_of_the_last_7_days(self):
        now = t.stamp()
        self.write(["2001-01-01T00:00:00+00:00 " + FROZE, now + " page: error TypeError at 1:2",
                    now + " page: more left out", now + " page server: Region set"])
        self.assertEqual(t.last_page_trouble(), now + " page: error TypeError at 1:2")

    def test_an_old_one_is_not_shown(self):
        self.write(["2001-01-01T00:00:00+00:00 " + FROZE, "rubbish page: error "])
        self.assertIsNone(t.last_page_trouble())

    def test_it_is_an_info_line_and_the_exit_code_stays(self):
        def run():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = t.cmd_selftest()
            return code, out.getvalue()
        self.write([])
        without, text = run()
        self.assertNotIn("page trouble", text)
        self.write([t.stamp() + " " + FROZE])
        code, text = run()
        self.assertEqual(code, without)
        self.assertRegex(text, r"INFO  last page trouble: \S+ " + re.escape(FROZE))


# ------------------------------------------------------------------ the page
# A made-up Worker, put before the page script: it records what the page tells it.
MADE_UP = """var TOLD=[],WORKERS=[];
var Blob=class{constructor(parts){this.text=parts.join("")}};
var URL={createObjectURL:b=>(WORKERS.push(b.text),"blob:made-up")};
var Worker=class{constructor(u){WORKERS.push(u);WORKERS.it=this}postMessage(m){TOLD.push(m)}};
location.href="http://127.0.0.1:47999/";location.origin="http://127.0.0.1:47999";
"""
# The worker's world: a clock the test moves, its interval, what it posts and fetches.
WORLD = """
let now=0;Date.now=()=>now;
const io={out:[],sent:[],setInterval(f,ms){this.f=f;this.ms=ms},postMessage(m){this.out.push(m)},
 fetch(u,o){this.sent.push(Object.assign({url:u,token:o.headers["X-Tracker-Token"]},JSON.parse(o.body)));return Promise.resolve()}};
pageWatch(io);
const say=m=>io.onmessage({data:m});
say({url:"http://h/api/page-trouble",token:"tk",page:"p1"});
const tick=(n=1)=>{for(let i=0;i<n;i++){now+=2000;io.f()}};
const pong=()=>say({pong:io.out[io.out.length-1].ping});
const reports=()=>io.sent.map(r=>[r.kind,r.seconds,r.step||null]);
"""


def with_worker():
    return page_text().replace("<script>\nconst TOKEN", "<script>\n" + MADE_UP + "const TOKEN")


@unittest.skipUnless(NODE, "node not installed")
class Worker(unittest.TestCase):
    def run_worker(self, scenario):
        return run_page("return (()=>{" + WORLD + scenario + "})();")

    def test_quiet_while_answered(self):
        got = self.run_worker("for(let i=0;i<30;i++){tick();pong()}return [io.sent.length,io.ms];")
        self.assertEqual(got, [0, 2000])

    def test_one_report_at_10_s_and_one_when_it_answers(self):
        got = self.run_worker('say({step:"draw"});tick();tick(4);const a=reports();tick(1);const b=reports();tick(5);'
                              'pong();return [a,b,reports(),io.sent[0].url,io.sent[0].token,io.sent[0].page];')
        froze = ["froze", 10, "draw"]
        self.assertEqual(got, [[], [froze], [froze, ["again", 20, None]], "http://h/api/page-trouble", "tk", "p1"])

    def test_the_worker_was_held_up_itself_or_the_computer_slept(self):
        got = self.run_worker("tick(3);now+=600000;io.f();tick(2);const a=reports();pong();"
                              "tick(6);now+=600000;pong();return [a,reports()];")
        self.assertEqual(got[0], [])
        self.assertEqual(got[1], [["froze", 10, "start"]], "no second line after the sleep")

    def test_held_for_a_box_or_a_hidden_document(self):
        got = self.run_worker("tick(2);say({hold:true});tick(30);say({hold:false});tick(3);return reports();")
        self.assertEqual(got, [])

    def test_the_leave_box_ends_with_the_next_answer(self):
        got = self.run_worker("tick();say({leave:true});tick(30);const a=reports();pong();tick(6);return [a,reports()];")
        self.assertEqual(got, [[], [["froze", 10, "start"]]])

    def test_an_answer_to_an_older_ping_is_not_an_answer(self):
        got = self.run_worker("tick();const old=io.out[0].ping;say({hold:true});say({hold:false});tick();"
                              "say({pong:old});tick(5);return reports();")
        self.assertEqual(got, [["froze", 10, "start"]])


@unittest.skipUnless(NODE, "node not installed")
class Page(unittest.TestCase):
    def test_the_worker_gets_its_address_and_answers_come_at_once(self):
        got = run_page("""return (()=>{WORKERS.it.onmessage({data:{ping:7}});
return [TOLD[0].url,TOLD[0].token,TOLD[0].page===PAGEID,TOLD[TOLD.length-1],WORKERS[0].includes("pageWatch")];})();""",
                       page=with_worker())
        self.assertEqual(got, ["http://127.0.0.1:47999/api/page-trouble", "__TOKEN__", True, {"pong": 7}, True])

    def test_steps(self):
        got = run_page("""return (()=>{const steps=()=>TOLD.map(m=>m.step);apply(snapOf());TOLD.length=0;render();
const a=steps();TOLD.length=0;box("q").oninput();return [a,steps()];})();""", page=with_worker())
        self.assertEqual(got[0][0], "draw")
        self.assertEqual(got[0][-1], "idle")
        self.assertEqual(got[1], ["search", "idle"])

    def test_the_word_after_the_script_is_idle(self):
        got = run_page("""return (()=>{const s=TOLD.filter(m=>m.step);return s[s.length-1].step;})();""",
                       page=with_worker())
        self.assertEqual(got, "idle")

    def test_no_worker_the_page_works_as_before(self):
        got = run_page("""return (()=>{showSnap(snapOf());return [watch===null,box("main").textContent.length>0];})();""")
        self.assertEqual(got, [True, True])

    def test_a_box_holds_the_watcher_and_the_server(self):
        got = run_page("""return (()=>{const seen=[];TOLD.length=0;confirm=()=>{seen.push(TOLD.map(m=>m.hold));return true};
const r=sure("x?");return [r,seen,TOLD.map(m=>m.hold),bodies("/api/page-trouble").map(b=>b.kind)];})();""",
                       page=with_worker())
        self.assertEqual(got, [True, [[True]], [True, False], ["hidden"]])

    def test_hidden_bye_and_back(self):
        got = run_page("""return (()=>{const on=(n,e)=>winListeners.filter(l=>l[0]===n).forEach(l=>l[1](e||{}));
const first=PAGEID;on("pagehide");on("pageshow",{persisted:true});
return [bodies("/api/page-trouble").map(b=>[b.kind,b.page===first]),first!==PAGEID,
 TOLD.filter(m=>"hold"in m).map(m=>m.hold)];})();""", page=with_worker())
        self.assertEqual(got, [[["bye", True]], True, [True, False]])

    def test_the_status_poll_names_the_page(self):
        got = run_page("""return (async()=>{await settle();const c=posts("/api/status")[0][1].headers;
return [c["X-Tracker-Page"]===PAGEID+" v",c["X-Tracker-Token"]];})();""")
        self.assertEqual(got, [True, "__TOKEN__"])

    def test_the_list_request_names_the_page_too(self):
        got = run_page("""return (async()=>{await settle();const c=posts("/api/sessions")[0][1].headers;
return [c["X-Tracker-Page"]===PAGEID+" v",c["X-Tracker-Token"]];})();""")
        self.assertEqual(got, [True, "__TOKEN__"])

    def test_errors_of_this_page_only_once_each_and_never_the_message(self):
        got = run_page("""return (()=>{const on=(n,e)=>winListeners.filter(l=>l[0]===n).forEach(l=>l[1](e));
const page="http://127.0.0.1:47999/";
const err=(filename,line)=>on("error",{filename,lineno:line,colno:17,error:new TypeError("a private name")});
err(page,1204);err(page,1204);err("chrome-extension://abc/x.js",3);err("",0);
const rej=stack=>on("unhandledrejection",{reason:{name:"RangeError",message:"private",stack}});
rej("RangeError: see http://127.0.0.1:47999/:9:9\\n    at JSON.parse (<anonymous>)\\n    at load ("+page+":55:6)");
rej("RangeError: x\\n    at f (chrome-extension://abc/x.js:1:2)\\n    at load ("+page+":66:6)");
on("unhandledrejection",{reason:"just words"});
on("error",{filename:page,lineno:5,colno:1,error:{name:"private words"}});
return posts("/api/page-trouble").map(c=>c[1].body);})();""", page=with_worker())
        sent = [json.loads(x) for x in got]
        self.assertEqual([(b["type"], b["line"], b["col"]) for b in sent],
                         [("TypeError", 1204, 17), ("RangeError", 55, 6), ("Error", 5, 1)])
        self.assertNotIn("private", "".join(got))

    def test_the_page_and_the_server_know_the_same_words(self):
        page = page_text()
        errs = json.loads("[" + re.search(r"const ERRS=\[(.*?)\]", page, re.S)[1] + "]")
        self.assertEqual(tuple(errs), web.PAGE_ERRORS)
        steps = set(re.findall(r'inStep\("(\w+)"', page)) | {"start", "idle"}
        self.assertEqual(steps, set(web.PAGE_STEPS))

    def test_a_list_that_cannot_be_drawn_is_reported_a_dead_server_is_not(self):
        got = run_page("""return (async()=>{const n=()=>posts("/api/page-trouble").length;
route("/api/sessions",()=>Promise.reject(new TypeError("Failed to fetch")));await load();await settle();const a=n();
const bad={run:RUN,get groups(){const e=new TypeError("x");e.stack="TypeError: x\\n    at f ("+location.href+":7:8)";throw e}};
route("/api/sessions",()=>Promise.resolve(answer(200,bad)));await load();await settle();return [a,n()];})();""",
                       page=with_worker())
        self.assertEqual(got, [0, 1])

    def test_no_bare_confirm_outside_the_helper(self):
        calls = [ln for ln in page_text().splitlines() if re.search(r"(?<![\w.])confirm\(", ln)]
        self.assertEqual(len(calls), 1, calls)
        self.assertTrue(calls[0].startswith("function sure("), calls[0])


if __name__ == "__main__":
    unittest.main()
