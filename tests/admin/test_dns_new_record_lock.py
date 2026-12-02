"""A record an administrator makes in Cloudflare is locked for users as chosen in its dialog: a proxied one is not
locked of itself (that is for records made outside Harbor)"""
import ast
import importlib.util
from pathlib import Path
import tempfile
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"
spec = importlib.util.spec_from_file_location("cloudflare_for_lock", ROOT_DIR / "lib/cloudflare.py")
cloudflare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cloudflare)
ZONE = "0" * 31 + "1"
RECORD = "a" * 32


class NewRecordLockTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.locks = str(Path(folder.name) / "locks.json")
		self.admin = True
		self.app = Flask(__name__)
		real = cloudflare

		class Cloudflare:
			CloudflareError = real.CloudflareError
			record_body = staticmethod(real.record_body)
			set_lock = staticmethod(real.set_lock)
			keep_open = staticmethod(real.keep_open)
			load_locks = staticmethod(real.load_locks)
			is_locked = staticmethod(real.is_locked)
			create = staticmethod(lambda settings, zone, body: {"id": RECORD, **body})

		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name == "api_dns_records"]
		self.ns = {"app": self.app, "request": request, "jsonify": jsonify, "_cloudflare": Cloudflare, "CLOUDFLARE_LOCKS": self.locks,
				   "dns_account": lambda: {"token": "t"}, "dns_zone_of": lambda settings, zone: {"id": zone, "name": "shop.dk"},
				   "cloudflare_part_of": lambda part: {"token": "t"}, "is_admin": lambda: self.admin, "audit": lambda text: None,
				   "error": lambda text, code=400: (jsonify(error=text), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "new record", "exec"), self.ns)

	def make(self, **body):
		with self.app.test_request_context(method="POST", json={"type": "CNAME", "name": "www", "content": "shop.dk", "ttl": 1, "proxied": True, **body}):
			self.ns["api_dns_records"](ZONE)
		return cloudflare.is_locked(cloudflare.load_locks(self.locks), ZONE, {"id": RECORD, "proxied": True})

	def test_a_proxied_record_an_administrator_makes_is_open_unless_locked(self):
		self.assertFalse(self.make(locked=False), "proxied, and not chosen locked: open to users")
		self.assertTrue(self.make(locked=True))

	def test_a_user_s_new_record_is_open_to_them(self):
		self.admin = False
		self.assertFalse(self.make())


if __name__ == "__main__":
	unittest.main()
