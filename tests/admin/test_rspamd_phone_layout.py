"""Mail, Rspamd on a phone: the visitor's chip is never under its Block button"""
import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parents[2] / "admin/static/style.css").read_text(encoding="utf-8")
WIDE = ".dns-group-rows:has(.rspamd-visitor-cell:not(:empty)) .rspamd-who small.rspamd-meta"


def phone_block():
	"""The phone's rules for the Rspamd list: the media block that lays out its line"""
	for match in re.finditer(r"@media \(max-width: 720px\) \{", CSS):
		depth, i = 1, match.end()
		while depth:
			depth += {"{": 1, "}": -1}.get(CSS[i], 0)
			i += 1
		block = CSS[match.end():i]
		if ".rspamd-line {" in block:
			return block
	raise AssertionError("no phone rules for the Rspamd line")


class PhoneLayout(unittest.TestCase):
	def test_phone_columns_beat_the_wide_visitor_column(self):
		# The wide screen's columns for a list with visitors (a 190px column) are more specific than a plain
		# .rspamd-meta rule: the phone's own must name the same selector, or the visitor is pushed under Block
		self.assertIn(WIDE, CSS)
		self.assertRegex(phone_block(), r"[^{}]*" + re.escape(WIDE) + r"[^{}]*\{[^{}]*grid-template-columns: auto auto minmax\(0, 1fr\) 110px;")

	def test_visitor_on_a_line_of_its_own_with_room_for_block(self):
		block = phone_block()
		self.assertRegex(block, r"\.rspamd-meta > \.rspamd-visitor-cell \{ grid-column: 1 / 4; grid-row: 3; \}")
		self.assertNotIn("padding-right: 118px", block)


if __name__ == "__main__":
	unittest.main()
