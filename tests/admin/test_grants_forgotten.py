"""A domain deleted in mailcow or taken out of Cloudflare, a site deleted and a database dropped: out of every user's
and template's access at once. A user's card showed a mail domain deleted until the user was saved again (1.0.132)"""
import ast
from pathlib import Path
import sys
import threading
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import mailcow  # noqa: E402

APP = ROOT_DIR / "admin/app.py"


def lifted(cfg, saved):
	nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in ("grants_forgotten", "forget_made_by")]
	ns = {"cfg": cfg, "CONFIG_LOCK": threading.Lock(), "save_config": lambda: saved.append(True), "_mailcow": mailcow, "audit": lambda message: None,
		  "has_members": lambda: False, "threading": threading, "push_master_users": lambda: None}
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "grants", "exec"), ns)
	return ns


class GrantsForgottenTests(unittest.TestCase):
	def setUp(self):
		self.cfg = {"users": [
			{"id": "u1", "name": "test", "mail": True, "mail_domains": {"502.dk": {}, "schlager.dk": {"mailboxes": 3}}, "dns": True, "dns_domains": ["502.dk", "tømrerentreprisen.dk"],
			 "sites": {"shop.dk": {"envs": ["main"]}, "other.dk": {}}, "connections": {"c1": {"databases": ["shop", "blog"]}, "c2": {"databases": ["*"]}}},
			{"id": "u2", "name": "only", "mail": True, "mail_domains": {"502.dk": {}}}],
			"user_templates": [{"name": "t", "access": {"mail": True, "mail_domains": {"502.dk": {}}}}], "made_by": {}}
		self.saved = []
		self.ns = lifted(self.cfg, self.saved)

	def test_a_mail_domain_deleted_leaves_every_user_and_template(self):
		self.assertEqual(self.ns["grants_forgotten"]("mail_domains", "502.dk"), ["test", "only", "a template"])
		self.assertEqual(self.cfg["users"][0]["mail_domains"], {"schlager.dk": {"mailboxes": 3}})
		# Left with none: Mail is off for them, as saving the user would make it
		self.assertEqual((self.cfg["users"][1]["mail_domains"], self.cfg["users"][1]["mail"]), ({}, False))
		self.assertEqual(self.cfg["user_templates"][0]["access"]["mail"], False)
		self.assertTrue(self.saved)

	def test_a_cloudflare_domain_compared_as_dns_does(self):
		self.ns["grants_forgotten"]("dns_domains", "xn--tmrerentreprisen-lxb.dk")
		self.assertEqual(self.cfg["users"][0]["dns_domains"], ["502.dk"])
		self.assertEqual(self.ns["grants_forgotten"]("dns_domains", "none.dk"), [])

	def test_a_site_deleted_and_a_database_dropped(self):
		self.ns["forget_made_by"]("sites", "shop.dk")
		self.assertEqual(list(self.cfg["users"][0]["sites"]), ["other.dk"])
		self.ns["forget_made_by"]("databases", "shop", "c1")
		self.assertEqual(self.cfg["users"][0]["connections"]["c1"]["databases"], ["blog"])
		# Every database on a connection (*) keeps that
		self.ns["forget_made_by"]("databases", "shop", "c2")
		self.assertEqual(self.cfg["users"][0]["connections"]["c2"]["databases"], ["*"])


if __name__ == "__main__":
	unittest.main()
