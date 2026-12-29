"""Mail, Status: mailcow's release notes, those after the version installed"""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("mailcow_releases", ROOT / "lib/mailcow.py")
mailcow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mailcow)
SOURCE = (ROOT / "admin/static/app.js").read_text()


class ReleaseTests(unittest.TestCase):
	def setUp(self):
		mailcow.RELEASES.update(checked=0.0, found=[])
		self.asked = 0

	def github(self, request, timeout):
		self.asked += 1
		return io.BytesIO(json.dumps([{"tag_name": tag, "body": f"notes {tag}", "prerelease": tag == "2027-01"}
			for tag in ("2026-12", "2026-12b", "2026-11b", "2026-12a", "2027-01", "nightly")]).encode())

	def test_those_after_the_one_installed_newest_first(self):
		versions = lambda installed: [item["version"] for item in mailcow.releases(installed, self.github)]
		self.assertEqual(versions("2026-12"), ["2026-12b", "2026-12a"])
		self.assertEqual(versions("2026-11b"), ["2026-12b", "2026-12a", "2026-12"])
		self.assertEqual(versions("2026-12b"), ["2026-12b"], "the newest: its own")
		self.assertEqual(self.asked, 1, "kept, not asked again")

	def test_github_away_is_said(self):
		def away(request, timeout):
			raise OSError("offline")
		with self.assertRaisesRegex(mailcow.MailcowError, "could not be read from GitHub"):
			mailcow.releases("2026-12", away)

	def test_code_in_the_notes_is_shown_as_written(self):
		start = SOURCE.index("function markdownBlock(")
		script = """const el = (tag, props = {}) => ({ tag, text: props.textContent || "", kids: [], append(...more) { this.kids.push(...more); } });
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
console.log(JSON.stringify(markdownBlock("- one **b**\\n```nginx\\n# if `x` [a](b)\\n```\\nafter").kids.map((kid) => [kid.tag, kid.text, kid.kids.map((item) => item.text ?? item)])));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(said, [["ul", "", ["one b"]], ["pre", "", ["# if `x` [a](b)\n"]], ["p", "after", []]])


if __name__ == "__main__":
	unittest.main()
