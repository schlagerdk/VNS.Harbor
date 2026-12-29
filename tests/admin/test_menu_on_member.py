"""The top menu is the master's own, whichever server is chosen in Settings"""
import json
from pathlib import Path
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()


class MenuOnMemberTests(unittest.TestCase):
	def test_a_member_without_sites_takes_nothing_from_the_menu(self):
		"""With sql-02 chosen, Web Server went from the top menu: it was the member's own menu"""
		start = SOURCE.index("async function api(url")
		script = """let currentUser = {}, serverContext = "";
const own = { admin: true, id: 1, menu: { web: true, sql: true }, menu_setting: { web: "auto" }, dns: true, mail: true, members: ["db"] };
const apiCall = async (url) => url === "/api/me" ? { ...own } : { admin: true, menu: { web: false, sql: true }, menu_setting: { web: "off" }, dns: false, mail: false, hosts_sites: false };
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
(async () => { const shown = (me) => [me.menu, me.menu_setting, me.dns, me.mail]; const home = shown(await api("/api/me"));
serverContext = "db"; const there = await api("/api/me"); console.log(JSON.stringify([home, shown(there), there.hosts_sites])); })();"""
		home, there, hosts = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(there, home)
		self.assertFalse(hosts, "the rest is the member's own")

	def test_the_menu_is_drawn_from_it_alone(self):
		start = SOURCE.index("function applyAccess()")
		self.assertIn("const menu = currentUser.menu;", SOURCE[start:SOURCE.index("\n}\n", start)])
		self.assertNotIn("menu-shown", SOURCE)


if __name__ == "__main__":
	unittest.main()
