"""The sidebar's Views menu (⋯) on tracker_page.html shows whole, over the list's top bar.

#side is sticky, so it is a stacking context of its own: the menu's z-index counts only inside it, and #side itself
has to be above the header while the menu is open. Reads only tracker_page.html; no server, nothing written.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import os
import re
import unittest

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tracker_page.html")


class ViewsMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PAGE, encoding="utf-8") as f:
            cls.page = f.read()

    def z(self, selector):
        m = re.search(r"(?:^|\})\s*" + re.escape(selector) + r"\{[^}]*?z-index:(\d+)", self.page, re.M)
        self.assertIsNotNone(m, "no z-index rule for " + selector)
        return int(m.group(1))

    def test_the_sidebar_is_above_the_top_bar_while_the_menu_is_open(self):
        self.assertGreater(self.z("#side:has(>.sec>#viewbtns.show)"), self.z("header"))

    def test_the_menu_stays_left_of_the_scrollbar(self):
        fn = self.page[self.page.index("function viewMenu"):self.page.index('$("#viewmore").onclick')]
        self.assertIn("documentElement.getBoundingClientRect().width", fn)


if __name__ == "__main__":
    unittest.main()
