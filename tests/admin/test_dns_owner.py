"""Whose a Cloudflare domain is: the users it is given to, else what an administrator noted (our own, or a customer's by
name until it is given to a user)"""
import ast
from pathlib import Path
import sys
import threading
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin/app.py"


class DnsOwnerTests(unittest.TestCase):
	def setUp(self):
		self.cfg = {"user": "martin", "name": "Martin", "users": [{"id": "u1", "name": "Jens", "role": "user", "dns": True, "dns_domains": ["jens.dk"]}]}
		self.saved = []
		self.app = Flask(__name__)
		zones = [{"id": "z1", "name": "shop.dk"}, {"id": "z2", "name": "jens.dk"}]
		names = ("api_dns_zones", "api_dns_zone_owner", "given_to")
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in names]
		self.ns = {"app": self.app, "cfg": self.cfg, "CONFIG_LOCK": threading.RLock(), "save_config": lambda: self.saved.append(True), "audit": lambda text: None,
				   "error": lambda text, code=400: (jsonify(error=text), code), "require_admin": lambda: None, "dns_account": lambda: {},
				   "cloudflare_zones": lambda settings, fresh=False: zones, "dns_zone_of": lambda settings, zone: next(item for item in zones if item["id"] == zone),
				   "me": lambda: {"id": access.ROOT, "role": "admin"}, "access": access, "request": request, "jsonify": jsonify,
				   "_cloudflare": type("C", (), {"CloudflareError": Exception})}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "dns owner", "exec"), self.ns)

	def zones(self):
		with self.app.test_request_context():
			return {item["name"]: (item["given_to"], item["owner"]) for item in self.ns["api_dns_zones"]().get_json()["zones"]}

	def note(self, zone, **body):
		with self.app.test_request_context(json=body):
			answer = self.ns["api_dns_zone_owner"](zone)
		return answer if isinstance(answer, tuple) else (answer, 200)

	def test_a_user_it_is_given_to_else_what_is_noted(self):
		self.assertEqual(self.zones(), {"shop.dk": ([], None), "jens.dk": (["Jens"], None)})
		self.assertEqual(self.note("z1", kind="customer", customer="  Ballerup   Super Arena ")[1], 200)
		self.assertEqual(self.zones()["shop.dk"], ([], {"kind": "customer", "customer": "Ballerup Super Arena"}))
		self.note("z1", kind="own")
		self.assertEqual(self.zones()["shop.dk"], ([], {"kind": "own"}))
		self.note("z1", kind="")
		self.assertEqual(self.zones()["shop.dk"], ([], None))
		self.assertEqual(len(self.saved), 3)

	def test_a_customer_needs_a_name(self):
		for body in ({"kind": "customer", "customer": " "}, {"kind": "someone"}, {"kind": "customer", "customer": "x" * 81}):
			with self.subTest(body=body):
				self.assertEqual(self.note("z1", **body)[1], 400)
		self.assertEqual(self.saved, [])


@unittest.skipUnless(__import__("shutil").which("node"), "Needs node")
class OwnerFilterTests(unittest.TestCase):
	def test_own_customers_and_not_noted(self):
		"""Customers: given to a user, or noted as a customer's; a user it is given to goes before what is noted"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		code = source[source.index("function dnsOwnerOf("):source.index("function drawDnsZones(")]
		code = code[:code.index("function drawDnsOwnerFilter(")]
		harness = """
const zones = [{ given_to: ["Jens"], owner: { kind: "own" } }, { owner: { kind: "own" } }, { owner: { kind: "customer", customer: "Arena" } }, {}];
const got = zones.map(dnsOwnerGroup).join(",");
if (got !== "customers,own,customers,none") throw new Error(got);
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
