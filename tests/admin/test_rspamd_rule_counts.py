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
	def chips(self, item, shown="[chip.children[0].icon, chip.children[1].textContent]"):
		code = APP[APP.index("function ruleHeat("):APP.index("// An IPv6 address short enough for its column")]
		script = """
const svgIcon = (name) => ({ icon: name });
const el = (tag, props, ...children) => ({ ...props, children });
""" + code + f"""
console.log(JSON.stringify(rspamdRuleCounts({json.dumps(item)}).map((chip) => {shown})));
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

	def hues(self, most, times):
		counts = [{"id": f"r{n}", "n": n, "count": most, "series": "0a1b2c3d"} for n in times]
		return [int(re.search(r"hsl\((\d+) ", style)[1]) for style in self.chips({"rule_counts": counts}, "chip.style")]

	def test_the_colour_goes_from_green_to_red_at_the_rules_count(self):
		"""1st and 2nd were the same grey (1.6.42)"""
		self.assertEqual(self.hues(3, [1, 2, 3, 4, 25]), [128, 42, 3, 3, 3])
		self.assertEqual(self.hues(2, [1, 2]), [128, 3])
		ten = self.hues(10, range(1, 11))
		self.assertEqual(ten, sorted(set(ten), reverse=True), "each nearer to red than the one before it")
		self.assertEqual((ten[0], ten[-1]), (128, 3))

	def test_those_after_the_rules_count_say_their_number(self):
		counts = [{"id": f"r{n}", "n": n, "count": 3, "series": "0a1b2c3d"} for n in (4, 5, 6, 11)]
		self.assertEqual(self.chips({"rule_counts": counts}, "chip.children[1].textContent"), ["4th", "5th", "6th", "11th"])


class Icons(unittest.TestCase):
	def test_every_icon_named_is_drawn(self):
		"""svgIcon("list") was none of the icons: an empty space (1.6.41)"""
		start = APP.index("const iconPaths = {")
		known = set(re.findall(r'^\t"?([\w-]+)"?: ', APP[start:APP.index("\n};", start)], re.M))
		self.assertEqual(set(re.findall(r'svgIcon\("([\w-]+)"\)', APP)) - known, set())


if __name__ == "__main__":
	unittest.main()
