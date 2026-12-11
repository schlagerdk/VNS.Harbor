"""Settings, Changes: what each site's folders say of their history (1.0.283)"""
import ast
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
import site_history  # noqa: E402

APP = ROOT / "admin/app.py"


class FakeApp:
	def route(self, *args, **kwargs):
		return lambda function: function


class HistorySitesTests(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		for name, value in (("HISTORY", os.path.join(self.tmp.name, "history")), ("SETTINGS", os.path.join(self.tmp.name, "history.json"))):
			if hasattr(site_history, name):
				self.addCleanup(setattr, site_history, name, getattr(site_history, name))
				setattr(site_history, name, value)
		self.site = Path(self.tmp.name, "www", "shop.example.com")
		self.site.mkdir(parents=True)
		(self.site / "app.py").write_text("print('hello')\n")
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_history_sites"]
		self.request = types.SimpleNamespace(method="GET", args={}, get_json=lambda silent=True: {})
		self.namespace = {"app": FakeApp(), "require_admin": lambda: None, "jsonify": lambda **data: data, "request": self.request,
			"site_history": site_history, "site_dirs": lambda: ["shop.example.com"], "ADMIN_SITE": "admin.example.com",
			"history_folders": lambda site: {"main": str(self.site)}, "history_ready": lambda site, folder: site_history.ensure(folder), "adopted_sites": lambda names: set()}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "history_sites", "exec"), self.namespace)

	def folder(self):
		return self.namespace["api_history_sites"]()["sites"][0]["folders"][0]

	def test_files_changed_while_it_is_off_are_no_history(self):
		"""Turned off, 111 said 39 KB and Clear history… with its start alone: its files had changed since"""
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		self.assertEqual(self.folder()["changed"], 1)
		site_history.track("shop.example.com", False)
		self.assertEqual(self.folder()["changed"], 0)
		self.assertEqual(self.folder()["snapshots"], 1)

	def test_turned_off_with_its_start_alone_takes_no_room(self):
		"""Turned off with nothing changed since its start: its start goes, and it is started again when turned on"""
		site_history.ensure(str(self.site))
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "on": False}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None)
		self.namespace["api_history_sites"]()
		self.assertFalse(site_history.started(str(self.site)))

	def test_turned_off_with_a_history_keeps_it(self):
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		site_history.snapshot(str(self.site), "auto")
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "on": False}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None)
		self.namespace["api_history_sites"]()
		self.assertEqual(site_history.count(str(self.site)), 2)


	def test_one_folder_turned_on_while_the_site_is_off_turns_on_alone(self):
		"""The site off, one environment On: the site with it, the others staying off"""
		self.namespace["history_folders"] = lambda site: {"main": str(self.site), "staging": str(self.site)}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None, threading=types.SimpleNamespace(
			Thread=lambda **kwargs: types.SimpleNamespace(start=lambda: None)), history_snapshot=lambda *args: None)
		site_history.track("shop.example.com", False)
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "env": "staging", "on": True}
		self.namespace["api_history_sites"]()
		self.assertTrue(site_history.tracked("shop.example.com", "staging"))
		self.assertFalse(site_history.tracked("shop.example.com", "main"))

	def test_a_history_left_from_an_older_harbor_is_counted_as_its_changes_says(self):
		"""After an update that left out more, the list said 3 changed and Changes said nothing: it started again there"""
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		exclude = Path(site_history.git_dir(str(self.site)), "info", "exclude")
		exclude.write_text("# an older Harbor's list\n")
		self.assertEqual(self.folder()["changed"], 0)
		self.assertEqual(self.folder()["snapshots"], 1)

	def test_an_environment_in_a_folder_of_its_own_is_listed_under_its_site_alone(self):
		"""kikayo's environments (help.kikayo.dk in its own folder) were listed again as sites of their own"""
		self.namespace["site_dirs"] = lambda: ["shop.example.com", "help.example.com"]
		self.namespace["adopted_sites"] = lambda names: {"help.example.com"}
		listed = [item["site"] for item in self.namespace["api_history_sites"]()["sites"]]
		self.assertEqual(listed, ["shop.example.com"])
		# Asked for by name (its main site's server asks for it so): still there
		self.request.args = {"site": "help.example.com"}
		self.assertEqual([item["site"] for item in self.namespace["api_history_sites"]()["sites"]], ["help.example.com"])

if __name__ == "__main__":
	unittest.main()
