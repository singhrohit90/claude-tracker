"""Your own commands (install --from) and the contract a replacement relies on."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tracker


def write(file, text, encoding="utf-8"):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding=encoding, newline="") as f:
        f.write(text)


def read(file):
    with open(file, encoding="utf-8") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, ".claude")
        self.own = os.path.join(self.tmp.name, "mine")
        os.makedirs(self.home)
        os.makedirs(self.own)
        env = {"TRACKER_HOME": self.home, "CLAUDE_CONFIG_DIR": self.home}
        p = unittest.mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        # nothing may reach a real Claude folder
        self.assertEqual(os.path.abspath(tracker.claude_dir()), os.path.abspath(self.home))

    def cmd(self, name):
        return os.path.join(self.home, "commands", name)

    def rules(self):
        return os.path.join(self.home, "tracker", "session-rules.md")


@unittest.skipUnless(os.name == "nt", "install sets up Windows; WslSource covers WSL")
class InstallFrom(Base):
    def install(self, *args, code=0):
        out = io.StringIO()
        with unittest.mock.patch.object(tracker, "_repo", return_value="C:/tools/claude-tracker"), \
                unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.cmd_install(list(args)), code, out.getvalue())
        return out.getvalue()

    def test_a_file_in_the_folder_replaces_one_built_in_file_and_is_remembered(self):
        write(os.path.join(self.own, "park.md"), "mine\r\n!`{{TRACKER}} mark park`\r\n{{RESUME}}\r\n", "utf-8-sig")
        out = self.install("--from", self.own)
        self.assertIn("park.md: from " + os.path.abspath(self.own), out)
        self.assertIn("close.md: built in", out)
        park = read(self.cmd("park.md"))
        self.assertTrue(park.startswith("mine\n!`python C:/tools/claude-tracker/tracker.py mark park`"), park)
        self.assertNotIn("{{", park)
        self.assertIn("mark done", read(self.cmd("close.md")))
        self.install()   # no --from: the saved folder is used again
        self.assertTrue(read(self.cmd("park.md")).startswith("mine"))
        self.install("--from", "off")
        self.assertFalse(read(self.cmd("park.md")).startswith("mine"))
        self.assertNotIn("commands_from", tracker.read_machine()[0])

    def test_the_machine_command_keeps_the_folder(self):
        write(os.path.join(self.own, "park.md"), "mine")
        self.install("--from", self.own)
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tracker.cmd_machine(["--label", "box"]), 0)
        self.assertEqual(tracker.command_source(), (os.path.abspath(self.own), ""))

    def test_a_folder_that_cannot_be_used_changes_nothing(self):
        cases = {"empty folder": lambda d: None,
                 "empty file": lambda d: write(os.path.join(d, "park.md"), " \n"),
                 "utf-16": lambda d: write(os.path.join(d, "park.md"), "mine", "utf-16"),
                 "a directory": lambda d: os.makedirs(os.path.join(d, "park.md")),
                 "unknown placeholder": lambda d: write(os.path.join(d, "park.md"), "{{TRAKCER}} status")}
        for n, (what, make) in enumerate(cases.items()):
            with self.subTest(what):
                d = os.path.join(self.tmp.name, f"bad{n}")
                os.makedirs(d)
                make(d)
                self.assertIn("Nothing installed or changed", self.install("--from", d, code=1))
                self.assertFalse(os.path.exists(os.path.join(self.home, "commands")))
                self.assertFalse(os.path.exists(os.path.join(self.home, "settings.json")))
                self.assertEqual(tracker.command_source(), ("", ""))
        self.assertIn("cannot read", self.install("--from", os.path.join(self.tmp.name, "missing"), code=1))

    def test_a_saved_folder_that_is_gone_never_falls_back_to_the_built_in_files(self):
        write(os.path.join(self.own, "park.md"), "mine")
        self.install("--from", self.own)
        os.remove(os.path.join(self.own, "park.md"))
        os.rmdir(self.own)
        self.install(code=1)
        self.assertTrue(read(self.cmd("park.md")).startswith("mine"))

    def test_a_v2_file_is_kept_as_bak_and_uninstall_removes_v2_and_v3(self):
        write(self.cmd("park.md"), "full v2 park\n\n" + tracker.MARK_V2 + "\n")
        out = self.install()
        self.assertIn("v2 commands", out)
        baks = [f for f in os.listdir(os.path.join(self.home, "commands")) if f.startswith("park.md.bak-")]
        self.assertEqual(len(baks), 1)
        self.assertIn("full v2 park", read(os.path.join(self.home, "commands", baks[0])))
        write(self.cmd("close.md"), "old\n\n" + tracker.MARK_V2 + "\n")
        with unittest.mock.patch("sys.stdout", io.StringIO()), \
                unittest.mock.patch.object(tracker, "_hub_firewall_rule_exists", return_value=False):
            self.assertEqual(tracker.cmd_uninstall([]), 0)
        self.assertFalse(os.path.exists(self.cmd("close.md")))
        self.assertFalse(os.path.exists(self.cmd("park.md")))

    def test_an_installed_copy_in_the_folder_gets_one_mark(self):
        write(os.path.join(self.own, "park.md"), "mine\n\n" + tracker.MARK_V2 + "\n")
        self.install("--from", self.own)
        park = read(self.cmd("park.md"))
        self.assertEqual(park.count("written by claude-tracker"), 1)
        self.assertIn(tracker.MARK, park)

    def test_the_folders_the_commands_are_installed_in_cannot_be_the_source(self):
        write(self.cmd("park.md"), "my own park")
        for folder in (os.path.join(self.home, "commands"), os.path.join(self.home, "tracker")):
            self.assertIn("is where the commands are installed", self.install("--from", folder, code=1))
        self.assertEqual(read(self.cmd("park.md")), "my own park")
        self.assertEqual(tracker.command_source(), ("", ""))

    def test_a_mistyped_placeholder_stops_and_a_ci_expression_does_not(self):
        for bad in ("{{ TRACKER }}", "{{RULES-READ}}", "{{TRACKER2}}"):
            write(os.path.join(self.own, "park.md"), bad)
            self.assertIn("does not know", self.install("--from", self.own, code=1), bad)
        write(os.path.join(self.own, "park.md"),
              "{{TRACKER}} mark park ${{ github.ref }} --format '{{.Names}}' {{ name }} see src/tracker.py")
        self.assertNotIn("WARNING", self.install("--from", self.own))

    def test_a_file_that_records_nothing_or_names_a_fixed_path_is_warned_about(self):
        write(os.path.join(self.own, "Park.md"), "!`python C:/old/tracker.py status`")
        out = self.install("--from", self.own)
        self.assertIn("park.md: from ", out)   # the capital letter does not matter
        self.assertIn("park.md has no {{TRACKER}} mark park", out)
        self.assertIn("park.md has a fixed path to tracker.py", out)

    def test_an_unreadable_machine_file_says_how_to_get_the_folder_back(self):
        write(tracker.machine_path(), "not json")
        self.assertIn("with --from <folder>", self.install(code=1))

    def test_selftest_accepts_a_command_that_needs_no_tracker_path_and_finds_a_moved_clone(self):
        write(os.path.join(self.own, "handoff.md"), "write the HANDOFF")
        self.install("--from", self.own)
        for gone in (True, False):
            with self.subTest(saved_folder_gone=gone):
                out = io.StringIO()
                repo = "C:/tools/claude-tracker" if gone else "C:/elsewhere/claude-tracker"
                with unittest.mock.patch.object(tracker, "_repo", return_value=repo), \
                        unittest.mock.patch.object(tracker, "command_source", return_value=("", "")), \
                        unittest.mock.patch("sys.stdout", out):
                    tracker.cmd_selftest()
                if gone:
                    self.assertIn("OK    session commands installed", out.getvalue())
                else:
                    self.assertIn("FAIL  session commands missing or pointing elsewhere", out.getvalue())

    def test_rules_without_the_contract_words_are_warned_about(self):
        write(os.path.join(self.own, "session-rules.md"), "## Next steps\n")
        out = self.install("--from", self.own)
        self.assertIn('does not mention "open question"', out)
        self.assertIn('does not mention "owner_line"', out)
        self.assertNotIn('does not mention "next step"', out)

    def test_selftest_says_when_the_folder_changed_since_install(self):
        write(os.path.join(self.own, "park.md"), "mine")
        self.install("--from", self.own)

        def selftest():
            out = io.StringIO()
            with unittest.mock.patch.object(tracker, "_repo", return_value="C:/tools/claude-tracker"), \
                    unittest.mock.patch("sys.stdout", out):
                tracker.cmd_selftest()
            return out.getvalue()

        self.assertIn("OK    session commands match", selftest())
        write(os.path.join(self.own, "park.md"), "mine, edited")
        self.assertRegex(selftest(), r"FAIL +installed commands differ from .*\(park\.md\)")


class WslSource(Base):
    def test_wsl_setup_uses_the_saved_folder_and_stops_before_copying_when_it_is_bad(self):
        wh = os.path.join(self.tmp.name, "root", "home", "u", ".claude")
        os.makedirs(wh)
        write(os.path.join(self.own, "park.md"), "mine {{TRACKER}}")
        tracker.ensure_machine()
        self.assertEqual(tracker._save_command_source(self.own), "")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": os.path.join(self.tmp.name, "root")}), \
                unittest.mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 0)
            park = read(os.path.join(wh, "commands", "park.md"))
            self.assertTrue(park.startswith("mine /usr/bin/python3 -I -S /home/u/"), park)
            os.remove(os.path.join(wh, "tracker", "tracker.py"))
            write(os.path.join(self.own, "park.md"), "")
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 1)
        self.assertFalse(os.path.exists(os.path.join(wh, "tracker", "tracker.py")))


class WslSelftest(Base):
    def test_a_replacement_without_a_tracker_path_passes_the_fallback_check(self):
        """Inside WSL no folder is saved: selftest must accept what wsl-setup wrote from your own set."""
        repo = os.path.dirname(os.path.abspath(tracker.__file__))
        texts, _, _ = tracker.load_templates()
        texts["can-close.md"] = "look around and report"
        for path, text in tracker.command_files(texts, self.home, f"python3 {repo}/tracker.py", "/r.md", "c",
                                                 tracker.COMMANDS).items():
            write(path, text)
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            tracker.cmd_selftest()
        self.assertIn("OK    session commands installed", out.getvalue())

    def test_a_path_that_cannot_be_resolved_does_not_stop_the_source_check(self):
        with unittest.mock.patch.object(tracker.os.path, "realpath", side_effect=OSError("no")):
            self.assertEqual(tracker.source_is_target(self.own), "")


class WslTargetIsNoSource(Base):
    def test_wsl_setup_refuses_its_own_commands_folder(self):
        wh = os.path.join(self.tmp.name, "root", "home", "u", ".claude")
        write(os.path.join(wh, "commands", "park.md"), "my own park")
        tracker.ensure_machine()
        self.assertEqual(tracker._save_command_source(os.path.join(wh, "commands")), "")
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": os.path.join(self.tmp.name, "root")}), \
                unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 1)
        self.assertIn("is where the commands are installed", out.getvalue())
        self.assertEqual(read(os.path.join(wh, "commands", "park.md")), "my own park")


class SavedFolderStays(Base):
    def test_every_writer_of_the_machine_file_keeps_it_and_the_page_cannot_set_it(self):
        tracker.ensure_machine()
        self.assertEqual(tracker._save_command_source(self.own), "")
        self.assertEqual(tracker.set_setup_choice(tracker.SETUP_CHOICES[0]), "")
        self.assertEqual(tracker.set_timezone("Asia/Singapore")[1], "")
        self.assertEqual(tracker.set_hub_proven("made-up-fingerprint"), "")
        ok, msg = tracker.set_connection("hubs", [{"url": "http://hub-a:47399"}])
        self.assertTrue(ok, msg)
        self.assertEqual(tracker.command_source(), (self.own, ""))
        self.assertFalse(tracker.set_connection(tracker.SOURCE_KEY, self.tmp.name)[0])
        self.assertEqual(tracker.command_source(), (self.own, ""))


@unittest.skipUnless(os.name == "nt", "install sets up Windows")
class TwoProfilesAndWsl(Base):
    def test_one_folder_serves_both_profiles_and_wsl_and_selftest_checks_each(self):
        work = os.path.join(self.tmp.name, ".claude-work")
        root = os.path.join(self.tmp.name, "root")
        wsl = os.path.join(root, "home", "u", ".claude")
        os.makedirs(work)
        os.makedirs(wsl)
        with open(os.path.join(self.home, "tracker-config.json"), "w", encoding="utf-8") as f:
            json.dump({"profiles": [{"dir": self.home, "label": "personal"}, {"dir": work, "label": "work"}]}, f)
        for s in tracker._setup_folders()[0]:
            self.assertTrue(os.path.abspath(s["dir"]).startswith(os.path.abspath(self.tmp.name)), s["dir"])
        write(os.path.join(self.own, "park.md"), "mine {{TRACKER}} {{RESUME}}")

        def run(fn, *args):
            out = io.StringIO()
            with unittest.mock.patch.object(tracker, "_repo", return_value="C:/tools/claude-tracker"), \
                    unittest.mock.patch("sys.stdout", out):
                fn(*args)
            return out.getvalue()

        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": root}):
            run(tracker.cmd_install, ["--from", self.own])
            run(tracker.cmd_wsl_setup, ["D", "u"])
            for folder in (self.home, work, wsl):
                self.assertTrue(read(os.path.join(folder, "commands", "park.md")).startswith("mine "), folder)
            out = run(tracker.cmd_selftest)
            for line in ("OK    profile personal: session commands match", "OK    profile work: session commands match",
                         "OK    WSL session commands match"):
                self.assertIn(line, out)
            write(os.path.join(self.own, "park.md"), "mine, edited")
            out = run(tracker.cmd_selftest)
            for line in ("FAIL  profile personal: installed commands differ",
                         "FAIL  profile work: installed commands differ", "FAIL  WSL commands differ"):
                self.assertIn(line, out)


class Patterns(unittest.TestCase):
    def test_mistyped_placeholders_and_the_commands_own_braces(self):
        for bad in ("{{TRAKCER}}", "{{rules-read}}", "{{Rules-Read}}", "{{ tracker }}", "{{tracker2}}",
                    "{{RULES READ}}", "{{ TRACKER }}"):
            self.assertEqual(tracker.unknown_placeholders(f"a {bad} b"), [bad], bad)
        for own in ("{{TRACKER}}", "{{.Names}}", "{{ name }}", "${{ github.ref }}", "{{ .Ports }}"):
            self.assertEqual(tracker.unknown_placeholders(f"a {own} b"), [], own)

    def test_a_fixed_path_is_seen_however_it_is_run(self):
        for run in ("python C:/old/tracker.py", "py C:/old/tracker.py", "py -3 C:/old/tracker.py",
                    "python -I C:/old/tracker.py", "python3 -u /home/u/tracker.py", "python \"C:/a b/tracker.py",
                    "python C:/Users/O'Brien/claude-tracker/tracker.py", "/usr/bin/python3 -I -S /home/u/tracker.py",
                    '"C:/Program Files/Python/python.exe" -I -S C:/x/tracker.py'):
            self.assertTrue(tracker.FIXED_PATH.search(run), run)
        for prose in ("see src/tracker.py", "copy old/tracker.py here", "python tracker.py install"):
            self.assertFalse(tracker.FIXED_PATH.search(prose), prose)


class Contract(Base):
    """What a replacement command set relies on (README, "Your own commands"). Change it only on purpose."""

    def test_placeholders_and_built_in_templates(self):
        self.assertEqual(tracker.PLACEHOLDERS, ("{{TRACKER}}", "{{RULES}}", "{{RULES_READ}}", "{{RESUME}}"))
        texts, own, why = tracker.load_templates()
        self.assertEqual((own, why), ([], ""))
        for name, text in texts.items():
            self.assertLessEqual(set(re.findall(r"\{\{[^}]*\}\}", text)), set(tracker.PLACEHOLDERS), name)
        self.assertEqual(tracker.rules_warnings(texts, [tracker.RULES_FILE]), [])
        for name in ("park.md", "close.md", "done.md"):
            self.assertIn("{{TRACKER}} mark ", texts[name])

    def test_status_fields(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(repo)
        sid = "44444444-4444-4444-4444-444444444444"
        write(os.path.join(repo, "HANDOFF.md"),
              f"Owner: {sid} (w)\n## 6. Next steps\n1. a\n## 7. Waiting for the user (open questions)\n- q\n")
        write(os.path.join(repo, "HANDOFF-other.md"), "Owner: 55555555-5555-5555-5555-555555555555 (o)\n")
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": sid}):
            s = json.loads(json.dumps(tracker.session_status(repo)))
        self.assertLessEqual({"self", "git", "handoffs", "learn", "claude_md"}, set(s))
        self.assertLessEqual({"id", "owner_line", "own_file"}, set(s["self"]))
        by = {x["file"]: x for x in s["handoffs"]}
        h, other = by["HANDOFF.md"], by["HANDOFF-other.md"]
        self.assertLessEqual({"file", "modified", "branch_line", "next_steps", "open_questions", "owner",
                              "owner_name"}, set(h))
        self.assertIn("owner_last_mark", other)   # only on another session's file
        self.assertEqual((h["owner"], h["next_steps"], h["open_questions"]), ("self", 1, 1))


if __name__ == "__main__":
    unittest.main()
