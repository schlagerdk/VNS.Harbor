"""A DNS or mail connection removed (Cloudflare, Simply.com, mailcow): what Harbor kept of the domains no connection has
any more is forgotten (users' DNS and mail domains, whose a domain is), while what a connection still has stays, and
nothing is forgotten by a connection that cannot be read"""
import ast
from pathlib import Path
import threading
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"
NAMES = ("domain_key", "dns_domains_known", "mail_domains_known", "domains_forgotten", "grants_forgotten")


class Failed(Exception):
	pass


class ConnectionRemovedTests(unittest.TestCase):
	def setUp(self):
		self.cf_zones = ["2dm.dk", "205.dk"]
		self.simply = None
		self.mailcow = None
		self.cfg = {
			"users": [{"name": "test", "dns": True, "dns_domains": ["205.dk", "502.dk"], "mail": True, "mail_domains": {"schlager.dk": {"mailboxes": 0}}}],
			"user_templates": [{"access": {"dns": True, "dns_domains": ["502.dk"]}}],
			"domain_owners": {"2dm.dk": {"kind": "own"}, "502.dk": {"kind": "own"}, "anden.dk": {"kind": "customer", "customer": "ANDEN"}},
		}
		test = self

		class Cloudflare:
			CloudflareError = Failed
			load = staticmethod(lambda: {"token": "t"} if test.cf_zones is not None else {})

		class Simply:
			SimplyError = Failed
			load = staticmethod(lambda: {"key": "k"} if test.simply is not None else {})

			@staticmethod
			def products(settings):
				if test.simply == "fails":
					raise Failed("down")
				return [{"name": name} for name in test.simply]

		class Mailcow:
			load = staticmethod(lambda: {"host": "m"} if test.mailcow is not None else {})
			ascii_host = staticmethod(lambda name: name.lower())

			@staticmethod
			def domains(settings):
				return [{"domain": name} for name in test.mailcow]

		class Log:
			exception = staticmethod(lambda *args: None)

		class App:
			logger = Log

		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in NAMES]
		self.ns = {"_cloudflare": Cloudflare, "_simply": Simply, "_mailcow": Mailcow, "app": App, "cfg": self.cfg, "CONFIG_LOCK": threading.RLock(),
				   "save_config": lambda: None, "audit": lambda text: None, "has_members": lambda: False,
				   "cloudflare_zones": lambda settings: [{"name": name} for name in test.cf_zones]}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "connection removed", "exec"), self.ns)

	def test_mailcow_removed_takes_its_domains_from_users(self):
		gone = self.ns["domains_forgotten"]()
		user = self.cfg["users"][0]
		self.assertEqual(user["mail_domains"], {})
		self.assertFalse(user["mail"], "Mail turned off with no domain left")
		# DNS: what Cloudflare still has stays, what nothing has goes
		self.assertEqual(user["dns_domains"], ["205.dk"])
		self.assertEqual(self.cfg["user_templates"][0]["access"]["dns_domains"], [])
		self.assertEqual(set(self.cfg["domain_owners"]), {"2dm.dk"})
		self.assertEqual(gone, ["502.dk", "anden.dk", "schlager.dk"])

	def test_a_domain_mail_or_simply_still_has_keeps_its_owner(self):
		self.cf_zones = None
		self.simply = ["502.dk"]
		self.mailcow = ["anden.dk", "schlager.dk"]
		self.ns["domains_forgotten"]()
		self.assertEqual(set(self.cfg["domain_owners"]), {"502.dk", "anden.dk"})
		self.assertEqual(self.cfg["users"][0]["dns_domains"], ["502.dk"])
		self.assertIn("schlager.dk", self.cfg["users"][0]["mail_domains"])

	def test_nothing_is_forgotten_by_a_connection_not_read(self):
		self.simply = "fails"
		self.ns["domains_forgotten"]()
		self.assertEqual(self.cfg["users"][0]["dns_domains"], ["205.dk", "502.dk"])
		self.assertEqual(len(self.cfg["domain_owners"]), 3, "owners wait until both DNS and mail are read")
		self.assertEqual(self.cfg["users"][0]["mail_domains"], {}, "mail, read, is still forgotten")


if __name__ == "__main__":
	unittest.main()
