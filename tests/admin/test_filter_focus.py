"""Settings' parts with a filter give it the focus when opened from the menu: Health and Usage did not (1.0.289)"""
from pathlib import Path
import re
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


class FilterFocusTests(unittest.TestCase):
	def test_every_part_with_a_filter_gives_it_the_focus(self):
		text = (ADMIN / "static/app.js").read_text()
		found = re.search(r"const filterOf = (\{[^}]*\})\[tab\];", text)
		self.assertIsNotNone(found)
		parts = dict(re.findall(r'(\w+): "([\w-]+)"', found.group(1)))
		html = (ADMIN / "templates/index.html").read_text()
		for tab in ("users", "templates", "convert", "export", "changes", "usage", "health"):
			self.assertIn(tab, parts, tab)
			self.assertIn(f'id="{parts[tab]}-filter"', html, tab)
			self.assertIn(f'id="{parts[tab]}-filter-box"', html, tab)
		# Usage shows its filter a frame after its list: told before the focus is given
		self.assertLess(text.index('if (tab === "usage") applyUsageFilter();'), text.index("if (filterOf && !$(`#${filterOf}-filter-box`).hidden"))


if __name__ == "__main__":
	unittest.main()
