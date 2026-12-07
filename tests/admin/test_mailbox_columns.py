"""A domain's mailboxes share their columns: each row was a grid of its own, so a longer address or last login moved
its bar, chips and buttons away from the row above's (1.0.222)"""
from pathlib import Path
import re
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
CSS = ROOT_DIR / "admin/static/style.css"
APP = ROOT_DIR / "admin/static/app.js"


class MailboxColumnsTests(unittest.TestCase):
	def test_the_rows_are_one_grid(self):
		css = CSS.read_text()
		self.assertRegex(css, r"\.mail-boxes \{ display: grid; grid-template-columns: [^}]+\}")
		rule = re.search(r"\.mail-boxes > \.mail-row \{([^}]*)\}", css)
		self.assertIsNotNone(rule)
		self.assertIn("grid-template-columns: subgrid", rule[1])
		self.assertIn("grid-column: 1 / -1", rule[1])

	def test_the_mailboxes_group_has_them(self):
		self.assertIn('mailboxes.length, newMailbox, boxRows, "mail-boxes")', APP.read_text())


if __name__ == "__main__":
	unittest.main()
