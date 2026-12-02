"""Who made a site: noted as it is made (also set up from a folder or imported from Windows), and once on each server the
sites made before Harbor kept it are its own administrator's (1.0.161). Most sites showed no Made by."""
import ast
from pathlib import Path
import sys
import threading
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin/app.py"


def lifted(cfg, saved, sites, uid="u1"):
	names = ("claim_unknown_sites", "maker", "made_by", "note_made", "remember_maker")
	nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in names]
	ns = {"cfg": cfg, "CONFIG_LOCK": threading.RLock(), "save_config": lambda: saved.append(True), "access": access, "time": __import__("time"),
		  "site_dirs": lambda: sorted(sites), "ADMIN_SITE": "admin.example.com", "me": lambda: {"id": uid}, "os": __import__("os"), "WEB_ROOT": "/var/www"}
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "made by", "exec"), ns)
	return ns


class MadeBySitesTests(unittest.TestCase):
	def setUp(self):
		self.cfg = {"user": "martin", "name": "Martin", "users": [{"id": "u1", "name": "Jens", "role": "user", "made": {"sites": ["jens.dk"]}}],
					"made_by": {"sites": {"known.dk": {"by": "u1", "at": 1}}}}
		self.saved = []
		self.sites = {"admin.example.com", "known.dk", "jens.dk", "old.dk", "imported.dk"}
		self.ns = lifted(self.cfg, self.saved, self.sites)

	def test_the_sites_not_known_are_the_administrators_once(self):
		self.ns["claim_unknown_sites"]()
		made = self.cfg["made_by"]["sites"]
		self.assertEqual({name: item["by"] for name, item in made.items()}, {"known.dk": "u1", "old.dk": access.ROOT, "imported.dk": access.ROOT})
		self.assertEqual(self.ns["made_by"]("sites", "old.dk"), "Martin")
		self.assertEqual(self.ns["made_by"]("sites", "jens.dk"), "Jens", "a user's own record stays theirs")
		# Once: a site that comes later is not claimed by it
		self.sites.add("later.dk")
		self.ns["claim_unknown_sites"]()
		self.assertNotIn("later.dk", made)
		self.assertEqual(len(self.saved), 1)

	def test_a_site_set_up_from_a_folder_or_imported_is_noted(self):
		noted = self.ns["remember_maker"]({"kind": "setup_site", "site": "old.dk"})
		noted(0)
		self.assertEqual(self.cfg["made_by"]["sites"]["old.dk"]["by"], "u1")
		noted = self.ns["remember_maker"]({"kind": "windows_import"})
		self.sites.add("from-windows.dk")
		noted(0)
		self.assertEqual(self.cfg["made_by"]["sites"]["from-windows.dk"]["by"], "u1")
		# Failed: nothing noted
		self.ns["remember_maker"]({"kind": "setup_site", "site": "imported.dk"})(1)
		self.assertNotIn("imported.dk", self.cfg["made_by"]["sites"])


if __name__ == "__main__":
	unittest.main()
