"""The regions kept out (Blocking…, Access): each tile wide enough for its name and its line, so North America and
"52 of 53 kept out" are whole, not cut or wrapped (1.0.238)"""
from pathlib import Path
import re
import unittest

STYLE = Path(__file__).resolve().parents[2] / "admin/static/style.css"


class RegionTilesTests(unittest.TestCase):
	def test_a_region_tile_has_room_for_its_text(self):
		css = STYLE.read_text()
		rule = next(line for line in css.splitlines() if line.startswith("dialog .access-regions {"))
		width = int(re.search(r"minmax\((\d+)px, 1fr\)", rule).group(1))
		self.assertGreaterEqual(width, 160, "North America in bold beside its globe and check needs about 160px")
		self.assertIn("dialog .access-regions .access-region-text small { white-space: nowrap; }", css)


if __name__ == "__main__":
	unittest.main()
