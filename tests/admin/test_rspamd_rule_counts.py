"""Mail, Rspamd: the chips that say how many times one of Harbor's rules had counted a message"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

APP = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text(encoding="utf-8")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class RuleCountChips(unittest.TestCase):
	def chips(self, item):
		code = APP[APP.index("function rspamdRuleCounts("):APP.index("// An IPv6 address short enough for its column")]
		script = """
const svgIcon = (name) => ({ icon: name });
const el = (tag, props, ...children) => ({ ...props, children });
""" + code + f"""
console.log(JSON.stringify(rspamdRuleCounts({json.dumps(item)}).map((chip) => [chip.children[0].icon, chip.children[1].textContent])));
"""
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
		return json.loads(done.stdout)

	def test_the_first_of_a_series_has_its_chip_too(self):
		"""Only the 2nd and 3rd had one (1.6.41)"""
		count = {"id": "message", "count": 3, "series": "0a1b2c3d"}
		self.assertEqual(self.chips({"rule_counts": [{**count, "n": 1}]}), [["rows", "1st"]])
		self.assertEqual(self.chips({"rule_counts": [{**count, "n": 2}]}), [["rows", "2nd"]])
		self.assertEqual(self.chips({"rules": [{"id": "message", "action": "watch"}], "rule_counts": [{**count, "n": 3}]}), [["eye", "3rd"]])
		self.assertEqual(self.chips({"rule_counts": []}), [])


class Icons(unittest.TestCase):
	def test_every_icon_named_is_drawn(self):
		"""svgIcon("list") was none of the icons: an empty space (1.6.41)"""
		start = APP.index("const iconPaths = {")
		known = set(re.findall(r'^\t"?([\w-]+)"?: ', APP[start:APP.index("\n};", start)], re.M))
		self.assertEqual(set(re.findall(r'svgIcon\("([\w-]+)"\)', APP)) - known, set())


if __name__ == "__main__":
	unittest.main()
