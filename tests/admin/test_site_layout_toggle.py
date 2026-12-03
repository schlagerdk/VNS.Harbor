"""Grid or list on the sites page is a choice only when there are sites: with none, it was shown all the same (the
grouping by server set it again after it was hidden)"""
from pathlib import Path
import re
import unittest

JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class SiteLayoutToggleTests(unittest.TestCase):
	def test_hidden_without_sites_also_when_not_grouped(self):
		script = JS.read_text()
		settings = re.findall(r'\$\("#site-layout-toggle"\)\.hidden = ([^;]+);', script)
		self.assertTrue(settings)
		# The last one set decides: it must keep it hidden without sites
		self.assertIn("visible.length === 0", settings[-1])


if __name__ == "__main__":
	unittest.main()
