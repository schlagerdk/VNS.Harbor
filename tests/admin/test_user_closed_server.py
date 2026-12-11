"""A user's access on a server that keeps its sites (Web Server…: Keeps its sites): no May create sites there (1.0.286)"""
from pathlib import Path
import re
import subprocess
import unittest

STATIC = Path(__file__).resolve().parents[2] / "admin/static"


class UserClosedServerTests(unittest.TestCase):
	def closed(self, user_server, current):
		"""Whether the editor is marked closed-access, as its own line works it out"""
		source = (STATIC / "app.js").read_text()
		found = re.search(r'\$\("#dlg-user"\)\.classList\.toggle\("closed-access", (.*?)\);\n', source, re.S)
		harness = f"""
const currentUser = {current};
const userServer = {user_server!r};
console.log(JSON.stringify(Boolean({found.group(1)})));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return result.stdout.strip() == "true"

	def test_this_server_keeping_its_sites_offers_no_new_site(self):
		"""Harbor Master set to Keeps its sites offered May create sites on itself"""
		self.assertTrue(self.closed("", '{"hosts_sites": true, "takes_sites": false, "members_closed": []}'))
		self.assertFalse(self.closed("", '{"hosts_sites": true, "takes_sites": true, "members_closed": []}'))
		self.assertTrue(self.closed("kikayo", '{"hosts_sites": true, "takes_sites": true, "members_closed": ["kikayo"]}'))
		self.assertFalse(self.closed("kikayo", '{"hosts_sites": true, "takes_sites": false, "members_closed": []}'))

	def test_its_part_is_hidden(self):
		css = (STATIC / "style.css").read_text()
		self.assertIn('#dlg-user.closed-access #user-web .option-row:has(input[name="create_sites"])', css)


if __name__ == "__main__":
	unittest.main()
