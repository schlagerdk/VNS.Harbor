"""Settings with a member chosen at the top: the parts that show every server at once are the master's alone (1.0.286)"""
from pathlib import Path
import re
import unittest

STATIC = Path(__file__).resolve().parents[2] / "admin/static"


class MemberTabsTests(unittest.TestCase):
	def test_every_master_wide_tab_is_hidden_on_a_member(self):
		"""Changes stood under Monitoring on kikayo, and could not be opened: the page sends a master-wide tab back to General"""
		source = (STATIC / "app.js").read_text()
		tabs = re.search(r"const MASTER_WIDE_TABS = \[([^\]]*)\]", source).group(1)
		names = re.findall(r'"([a-z]+)"', tabs)
		css = (STATIC / "style.css").read_text()
		hidden = set(re.findall(r"body\.on-member #server-tab-([a-z]+)", css))
		self.assertEqual(sorted(set(names) - hidden), [])


if __name__ == "__main__":
	unittest.main()
