"""Settings' Software follows what the server the page is on hosts: the master's and a member's chosen at the top alike (1.0.288)"""
import json
from pathlib import Path
import re
import subprocess
import unittest

STATIC = Path(__file__).resolve().parents[2] / "admin/static"


def lift(source, name):
	start = source.index(f"function {name}(")
	end = source.index("\n}\n", start) + 3
	return source[start:end]


class MemberSoftwareTests(unittest.TestCase):
	def classes(self, user, context):
		"""The body's classes markServer leaves for a user's /me, on a member (context) or the master"""
		source = (STATIC / "app.js").read_text()
		script = "\n".join([
			"const classes = new Set();",
			"const document = { body: { classList: { toggle: (name, on) => on ? classes.add(name) : classes.delete(name) } } };",
			f"let currentUser = {json.dumps(user)};",
			f"let serverContext = {json.dumps(context)};",
			lift(source, "serverLacks"),
			# markServer's first two lines: what it marks for Software
			"function markServer() {\n" + "\n".join(lift(source, "markServer").splitlines()[1:3]) + "\n}",
			"markServer();",
			"console.log(JSON.stringify([...classes].sort()));",
		])
		return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)

	def test_a_member_without_sql_has_no_sql_server(self):
		"""kikayo with SQL Server… off kept SQL Server in Software, as only the master's own page followed it"""
		self.assertEqual(self.classes({"admin": True, "hosts_sites": True, "hosts_sql": False}, "kikayo"), ["no-sql-here"])

	def test_a_member_without_sites_has_no_dotnet_or_node(self):
		self.assertEqual(self.classes({"admin": True, "hosts_sites": False, "hosts_sql": True}, "kikayo"), ["no-sites-here"])

	def test_an_older_member_keeps_its_software(self):
		"""One that does not say (an older Harbor) is not taken for one that hosts nothing"""
		self.assertEqual(self.classes({"admin": True}, "kikayo"), [])

	def test_the_css_hides_each_part_by_itself(self):
		css = (STATIC / "style.css").read_text()
		self.assertIn("body.no-sql-here:not(.master-has-sql) #server-tab-sql", css)
		self.assertIn("body.no-sites-here:not(.master-has-dotnet) #server-tab-dotnet", css)
		self.assertNotRegex(css, r"is-master[^{]*#server-tab-(sql|dotnet|node)")


if __name__ == "__main__":
	unittest.main()
