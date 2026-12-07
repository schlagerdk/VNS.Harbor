"""An environment's Uses tells its folder on disk of the limit it is held to, as Usage has it: the one given to the
environment, else the site's own where the site is that folder alone (1.0.218)"""
import ast
from pathlib import Path
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


def site_usage(limits, owners, latest, folders=None):
	tree = ast.parse(APP.read_text(encoding="utf-8"))
	node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "site_usage")
	usage = type("Usage", (), {"load_limits": staticmethod(lambda data: limits), "plain_users": staticmethod(lambda data: []),
	                           "site_owners": staticmethod(lambda users: owners),
	                           "site_limit": staticmethod(lambda user, site: (user.get("limits") or {}).get("site_mb"))})
	health = type("Health", (), {"sites_latest": staticmethod(lambda: latest), "sites_disk": staticmethod(lambda: folders or {})})
	scope = {"DATA": "/nowhere", "_usage": usage, "_health": health}
	exec(compile(ast.Module([node], []), str(APP), "exec"), scope)
	return scope["site_usage"]


class SiteUsageLimitTests(unittest.TestCase):
	def test_the_limit_of_its_folder_is_put_beside_what_it_uses(self):
		sites = [{"name": "444.example.com", "environments": [{"key": "main", "unit": "444.example.com"}]},
		         {"name": "shop.dk", "environments": [{"key": "main", "unit": "shop.dk"}, {"key": "prod", "unit": "", "mode": "remote"}]},
		         {"name": "blog.dk", "environments": [{"key": "main", "unit": "blog.dk"}]}]
		limits = {"site|444.example.com": 500, "site|shop.dk": 2000, "environment|shop.dk|prod": 800}
		owners = {"blog.dk": {"limits": {"site_mb": 300}}}
		site_usage(limits, owners, {"444.example.com": {"disk_mb": 237}})(sites)
		limit = lambda site, env: sites[site]["environments"][env]["disk_limit"]
		self.assertEqual(limit(0, 0), {"mb": 500, "kind": "site"}, "the site is its one folder: its limit is that folder's")
		self.assertEqual(sites[0]["environments"][0]["usage"], {"disk_mb": 237})
		self.assertEqual(limit(1, 0), {"mb": 2000, "kind": "site", "shared": True}, "the site's limit, for all its environments together")
		self.assertEqual(limit(1, 1), {"mb": 800, "kind": "environment"}, "one given to the environment, also on another server")
		self.assertEqual(limit(2, 0), {"mb": 300, "kind": "user"}, "its user's limit, where the server sets none")

	def test_one_on_another_server_keeps_what_it_says_it_uses_there(self):
		there = {"ram_mb": 235, "disk_mb": 230}
		sites = [{"name": "shop.dk", "environments": [{"key": "main", "unit": "shop.dk"},
		                                              {"key": "prod", "unit": "shop.dk", "mode": "remote", "usage": there}]}]
		site_usage({}, {}, {"shop.dk": {"ram_mb": 900}})(sites)
		self.assertEqual(sites[0]["environments"][0]["usage"], {"ram_mb": 900})
		self.assertIs(sites[0]["environments"][1]["usage"], there, "not this server's site of the same name")

	def test_a_static_site_has_its_folder_on_disk_alone(self):
		sites = [{"name": "Static.dk", "environments": [{"key": "main", "unit": "", "path": "Static.dk"}]}]
		site_usage({}, {}, {}, {"static.dk": {"disk_mb": 40, "disk_total_mb": 20000}})(sites)
		self.assertEqual(sites[0]["environments"][0]["usage"], {"disk_mb": 40, "disk_total_mb": 20000}, "Apache serves it: no memory or CPU of its own")

	def test_a_user_is_shown_the_disk_against_a_limit_alone(self):
		tree = ast.parse(APP.read_text(encoding="utf-8"))
		node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "user_usage_of")
		scope = {}
		exec(compile(ast.Module([node], []), str(APP), "exec"), scope)
		shown = scope["user_usage_of"]
		usage = {"ram_mb": 495, "cpu": 0.1, "total_mb": 32768, "cpus": 128, "disk_mb": 268, "disk_total_mb": 40000}
		limited = shown({"key": "main", "usage": usage, "disk_limit": {"mb": 500, "kind": "site"}})
		shared = shown({"key": "main", "usage": usage, "disk_limit": {"mb": 2000, "kind": "site", "shared": True}})
		self.assertEqual(shared["disk_limit"], {"mb": 2000, "kind": "site", "shared": True})
		self.assertEqual((limited["usage"], limited["disk_limit"]), ({"disk_mb": 268}, {"mb": 500, "kind": "site"}), "not the server's memory and CPU")
		open_ended = shown({"key": "main", "usage": usage, "disk_limit": {"mb": None, "kind": "site"}})
		self.assertNotIn("usage", open_ended, "no limit: nothing to show them")
		self.assertNotIn("disk_limit", open_ended)


if __name__ == "__main__":
	unittest.main()
