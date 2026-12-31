# So that "python -m unittest tests.test_x" finds safe_home, which every test file imports.
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
