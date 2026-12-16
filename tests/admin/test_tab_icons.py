"""Every tab whose icon the page names has one: an unknown name is an empty icon, and an error in the console"""
from pathlib import Path
import re
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


class TabIconTests(unittest.TestCase):
	def test_the_sql_tabs_have_icons_that_are_there(self):
		source = (ADMIN / "static/app.js").read_text()
		start = source.index("const iconPaths = {")
		icons = set(re.findall(r'(?:^\t|, )"?([\w-]+)"?:\s*"', source[start:source.index("\n};", start)], re.M))
		page = (ADMIN / "templates/index.html").read_text()
		tabs = re.findall(r"<button[^>]*>", page[page.index('<nav id="sql-tabs"'):].split("</nav>")[0])
		self.assertEqual(len(tabs), 3)
		for tab in tabs:
			with self.subTest(tab=tab):
				self.assertIn((re.findall(r'data-icon="([^"]+)"', tab) or [""])[0], icons)
		# Nor is one named anywhere that is not there
		self.assertEqual(set(re.findall(r'data-icon="([\w-]+)"', page)) - icons, set())


if __name__ == "__main__":
	unittest.main()
