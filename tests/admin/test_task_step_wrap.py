"""A step's text in the steps window breaks a long word (Harbor's SSH key in Add server's warning) where it must: it ran
past the window's edge and was cut off (1.0.222)"""
from pathlib import Path
import re
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
CSS = ROOT_DIR / "admin/static/style.css"


class TaskStepWrapTests(unittest.TestCase):
	def test_a_long_word_is_broken(self):
		rule = re.search(r"(?m)^\.task-step-text \{([^}]*)\}", CSS.read_text())
		self.assertIsNotNone(rule)
		self.assertIn("overflow-wrap: anywhere", rule[1])
		self.assertIn("min-width: 0", rule[1], "so the flex row lets it shrink")


if __name__ == "__main__":
	unittest.main()
