"""The safety net of the tests (safe_home.py). Run: python -m unittest discover -s tests -p "test_safe_home.py" """
import os
import shutil
import tempfile
import unittest
import unittest.mock

import safe_home
import tracker

HERE = os.path.dirname(os.path.abspath(__file__))


class SafeHome(unittest.TestCase):
    def test_every_test_file_imports_it(self):
        missing = []
        for n in sorted(os.listdir(HERE)):
            if n.startswith("test_") and n.endswith(".py"):
                with open(os.path.join(HERE, n), encoding="utf-8") as f:
                    if "\nimport safe_home" not in f.read():
                        missing.append(n)
        self.assertEqual(missing, [])

    def test_the_tracker_home_of_a_test_process_is_throwaway(self):
        self.assertFalse(safe_home.inside_real(os.environ["TRACKER_TEST_HOME"]))
        self.assertFalse(safe_home.inside_real(tracker.home()))
        self.assertTrue(safe_home.inside_real(os.path.join(safe_home.REAL, ".claude", "tracker.log")))
        self.assertTrue(safe_home.inside_real(os.path.join(safe_home.REAL, ".claude-work", "x")))

    def test_a_write_to_the_real_folder_is_refused_and_noted(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        folder = os.path.join(tmp, ".claude")   # a made-up "real" folder
        os.makedirs(folder)
        record = os.path.join(tmp, "refused")
        with unittest.mock.patch.object(safe_home, "REAL", tmp), \
                unittest.mock.patch.dict(os.environ, {safe_home.REFUSED: record, "TRACKER_HOME": folder}):
            with self.assertRaises(PermissionError):
                open(os.path.join(folder, "session-moving.json"), "w")
            with self.assertRaises(PermissionError):
                fd, _ = tempfile.mkstemp(dir=folder)
            tracker.log("from a test")
        self.assertEqual(os.listdir(folder), [])
        with open(record, encoding="utf-8") as f:
            noted = f.read().split()
        self.assertEqual((noted[0], noted[-1]), ("session-moving.json", "tracker.log"))


if __name__ == "__main__":
    unittest.main()
