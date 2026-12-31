"""selftest's status words: coloured in a terminal only; the last hook error is a warning."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import os
import re
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import tracker  # noqa: E402
import test_install_profiles as tip  # noqa: E402

CODES = {"OK": "\x1b[32m", "INFO": "\x1b[33m", "WARN": "\x1b[38;5;208m", "FAIL": "\x1b[31m"}
RESET = "\x1b[0m"
ENABLE_VT = 4


class Terminal(io.StringIO):
    def isatty(self):
        return True


class NoIsatty:
    """A stdout replacement that only writes."""
    def __init__(self):
        self.parts = []

    def write(self, s):
        self.parts.append(s)

    def flush(self):
        pass


class Console:
    """Stands in for tracker._console_mode: the mode of a console, and the modes set on it."""
    def __init__(self, mode=3, refuse=""):
        self.mode, self.refuse, self.set = mode, refuse, []

    def __call__(self, new=None):
        if new is None:
            return None if self.refuse == "get" else self.mode
        if self.refuse == "set":
            return False
        self.set.append(new)
        self.mode = new
        return True


class Base(tip.SelftestBase):
    def setUp(self):
        super().setUp()
        p = unittest.mock.patch.dict(os.environ, {"TERM": "xterm"})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("NO_COLOR", None)
        self.fake_setup(self.personal)
        self.good_machine()

    def run_on(self, out, console=None, platform="win32"):
        """selftest writing to out, as on `platform` with `console`: the exit code."""
        with unittest.mock.patch("sys.stdout", out), \
                unittest.mock.patch.object(tracker, "_console_mode", console or Console()), \
                unittest.mock.patch.object(tracker.sys, "platform", platform):
            return tracker.cmd_selftest()

    def output(self, out=None, **kw):
        out = out or Terminal()
        self.run_on(out, **kw)
        return out.getvalue()

    def hook_error(self):
        tip.write_text(os.path.join(self.personal, "tracker.log"), "t1 hook error: boom\n")


class Colours(Base):
    def test_not_a_terminal_has_no_escape_code_and_leaves_the_console_alone(self):
        console = Console()
        out = io.StringIO()
        self.run_on(out, console)
        self.assertIn("OK    python ", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())
        self.assertEqual(console.set, [])

    def test_a_stdout_without_isatty_is_not_a_terminal(self):
        out = NoIsatty()
        self.run_on(out)
        self.assertNotIn("\x1b", "".join(out.parts))

    def test_each_word_has_its_colour_and_the_padding_is_outside(self):
        self.hook_error()
        tip.write_text(os.path.join(self.personal, "tracker-config.json"), '{"ask_paragraphs": 0}')
        plain = self.output(io.StringIO())
        for platform in ("win32", "linux"):
            text = self.output(platform=platform)
            for word, code in CODES.items():
                self.assertIn(f"{code}{word}{RESET}{' ' * (6 - len(word))}", text, (platform, word))
            self.assertEqual(re.sub("\x1b\\[[0-9;]*m", "", text), plain)
            self.assertTrue(all(x.startswith("\x1b[") for x in text.splitlines()), text)

    def test_the_replacement_files_warning_has_its_word_in_amber(self):
        line = "WARNING: your close.md has no mark"
        with unittest.mock.patch.object(tracker, "command_source", lambda: ("mine", "")), \
                unittest.mock.patch.object(tracker, "load_templates", lambda d: ({}, [], "")), \
                unittest.mock.patch.object(tracker, "rules_warnings", lambda texts, own: [line]), \
                unittest.mock.patch.object(tracker, "command_files", lambda *a: {}), \
                unittest.mock.patch.object(tracker, "differing", lambda files: []):
            self.assertIn(f"{CODES['WARN']}WARNING{RESET}: your close.md has no mark\n", self.output())
            self.assertIn(line + "\n", self.output(io.StringIO()))

    def test_no_color_and_a_dumb_terminal_turn_it_off(self):
        for env in ({"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with unittest.mock.patch.dict(os.environ, env):
                self.assertNotIn("\x1b", self.output(), env)
        with unittest.mock.patch.dict(os.environ, {"NO_COLOR": ""}):
            self.assertIn(CODES["OK"], self.output())


class WindowsConsole(Base):
    def test_processing_is_turned_on_and_the_mode_put_back(self):
        console = Console(mode=3)
        self.assertIn(CODES["OK"], self.output(console=console))
        self.assertEqual(console.set, [3 | ENABLE_VT, 3])

    def test_already_on_sets_nothing(self):
        console = Console(mode=3 | ENABLE_VT)
        self.assertIn(CODES["OK"], self.output(console=console))
        self.assertEqual(console.set, [])

    def test_a_refused_call_means_no_colour_and_no_error(self):
        for refuse in ("get", "set"):
            out = Terminal()
            self.assertEqual(self.run_on(out, Console(refuse=refuse)), 0, out.getvalue())
            self.assertNotIn("\x1b", out.getvalue(), refuse)

        def broken(new=None):
            raise OSError("no console")
        self.assertNotIn("\x1b", self.output(console=broken))

    def test_the_mode_is_put_back_after_an_exception(self):
        console = Console(mode=3)
        with unittest.mock.patch.object(tracker, "last_error", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                self.run_on(Terminal(), console)
        self.assertEqual(console.mode, 3)


class HookErrorIsAWarning(Base):
    def test_warn_and_exit_0(self):
        self.hook_error()
        out = io.StringIO()
        self.assertEqual(self.run_on(out), 0, out.getvalue())
        self.assertIn("WARN  last hook error: t1 hook error: boom", out.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()
