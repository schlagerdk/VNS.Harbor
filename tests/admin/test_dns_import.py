"""Import on a domain's DNS: a zone file read first (nothing made), then only what the domain has not made, each new
record open to users as one made in the dialog"""
import ast
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, ROOT_DIR / path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


cloudflare = load("cloudflare_for_import", "lib/cloudflare.py")
zonefile = load("zonefile_for_import", "lib/zonefile.py")
ZONE = "0" * 31 + "1"
NAMES = ("ZONE_FILE_MAX", "ZONE_FILE_RECORDS", "dns_import_plan", "dns_import_shown", "dns_import_answer", "dns_zone_file", "api_dns_import", "api_dns_export")
FILE = """$ORIGIN shop.dk.
@	3600	IN	A	203.0.113.10
www	3600	IN	CNAME	shop.dk.
www	3600	IN	CNAME	shop.dk.
@	3600	IN	MX	10 mx.example.com.
"""


class DnsImportTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.locks = str(Path(folder.name) / "locks.json")
		self.made = []
		self.admin = True
		have = [{"id": "b" * 32, "type": "A", "name": "shop.dk", "content": "203.0.113.10", "ttl": 1, "proxied": True}]
		made = self.made
		real = cloudflare

		class Cloudflare:
			CloudflareError = real.CloudflareError
			TTLS, TYPES = real.TTLS, real.TYPES
			record_body = staticmethod(real.record_body)
			set_lock = staticmethod(real.set_lock)
			keep_open = staticmethod(real.keep_open)
			load_locks = staticmethod(real.load_locks)
			records = staticmethod(lambda settings, zone: have)

			@staticmethod
			def create(settings, zone, body):
				made.append(body)
				return {"id": f"{len(made):032x}"}

		self.app = Flask(__name__)
		nodes = [node for node in ast.parse(APP.read_text()).body
				 if isinstance(node, ast.FunctionDef) and node.name in NAMES or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in NAMES]
		self.ns = {"app": self.app, "request": request, "jsonify": jsonify, "time": time, "_cloudflare": Cloudflare, "_zonefile": zonefile,
				   "CLOUDFLARE_LOCKS": self.locks, "dns_zone_of": lambda settings, zone: {"id": zone, "name": "shop.dk", "name_servers": ["a.ns.cloudflare.com"]},
				   "cloudflare_part_of": lambda part: {"token": "t"}, "is_admin": lambda: self.admin, "audit": lambda text: None,
				   "error": lambda text, code=400: (jsonify(error=text), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "dns import", "exec"), self.ns)

	def post(self, **body):
		with self.app.test_request_context(method="POST", json=body):
			answer = self.ns["api_dns_import"](ZONE)
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_read_first_then_only_what_is_missing_is_made(self):
		answer, code = self.post(text=FILE, dry=True)
		self.assertEqual(code, 200)
		self.assertEqual(self.made, [], "a dry read makes nothing")
		plan = answer.get_json()
		self.assertEqual([item["type"] for item in plan["make"]], ["CNAME", "MX"])
		# Those the domain has already are shown, each once
		self.assertEqual([(item["type"], item["name"]) for item in plan["there"]], [("A", "shop.dk")])
		answer, _ = self.post(text=FILE, dry=False)
		self.assertEqual(answer.get_json()["made"], 2)
		self.assertEqual([body["type"] for body in self.made], ["CNAME", "MX"])
		# An administrator's imported records are open to users, as the dialog's are unless locked
		locks = cloudflare.load_locks(self.locks)
		self.assertFalse(cloudflare.is_locked(locks, ZONE, {"id": f"{1:032x}", "proxied": True}))

	def test_an_empty_file_is_said(self):
		answer, code = self.post(text="  ", dry=True)
		self.assertEqual(code, 400)
		self.assertIn("Paste a zone file", answer.get_json()["error"])

	def test_export_has_the_records_and_not_the_domain_s_own_name_servers(self):
		"""Its name servers are its DNS host's, set by the host it goes to and left out by an import (1.0.195)"""
		with self.app.test_request_context():
			file = self.ns["api_dns_export"](ZONE).get_json()
		self.assertEqual(file["name"], "shop.dk.zone")
		self.assertNotIn("a.ns.cloudflare.com", file["text"])
		self.assertIn("203.0.113.10 ; cf_tags=cf-proxied:true", file["text"])

	def test_a_part_handed_elsewhere_keeps_its_name_servers(self):
		records = [{"type": "NS", "name": "shop.dk", "content": "a.ns.cloudflare.com", "ttl": 86400},
			{"type": "NS", "name": "lab.shop.dk", "content": "ns1.example.net", "ttl": 3600}]
		text = self.ns["dns_zone_file"](records, "shop.dk")["text"]
		self.assertNotIn("a.ns.cloudflare.com", text)
		self.assertIn("ns1.example.net.", text)


if __name__ == "__main__":
	unittest.main()
