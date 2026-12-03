"""The admin site's Blocking…: Reached from in its Apache config, countries and regions kept out by Harbor itself, an
address always allowed never kept out (nor blocked for failed sign-ins), addresses blocked by hand beside those blocked
after failed sign-ins, what those kept out get, and never rules that keep out the administrator setting them: their
own address is let in with them"""
import ast
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

from flask import Flask, jsonify, redirect, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import geoip  # noqa: E402

APP = ROOT_DIR / "admin/app.py"
NAMES = ("access_rules", "always_allowed", "country_refused", "never_blocked", "kept_out_answer", "blocked_ips", "write_blocked",
		 "BlockingError", "parse_blocking", "blocking_answer", "fetch_geoip_when_needed", "audit_blocking", "admin_apache_access",
		 "admin_blocking_rules", "save_admin_blocking", "api_site_blocking", "MAX_ALLOWED", "KEPT_OUT")
# Where each address is, as the database would say
PLACES = {"77.88.8.8": ("RU", "EU"), "203.0.113.5": ("CN", "AS"), "185.150.199.37": ("DK", "EU"), "198.51.100.9": ("RU", "EU")}


class FakeGeoip:
	COUNTRY_CODES = geoip.COUNTRY_CODES
	CONTINENTS = geoip.CONTINENTS
	countries = staticmethod(geoip.countries)

	@staticmethod
	def where(address):
		return PLACES.get(address, ("", ""))

	@staticmethod
	def state():
		return {"ready": True, "built": 0, "attribution": "", "attribution_url": ""}


class Apache:
	"""harbor admin access, as the admin's config would answer it"""
	def __init__(self):
		self.settings = {"addresses": [], "response": "forbidden", "target": ""}
		self.calls = []

	def run(self, argv, **kwargs):
		self.calls.append(argv)
		if "--everyone" in argv:
			self.settings = {"addresses": [], "response": "forbidden", "target": ""}
		elif "--allow" in argv:
			others = argv.index("--others")
			self.settings = {"addresses": argv[argv.index("--allow") + 1:others], "response": argv[others + 1],
							 "target": argv[argv.index("--redirect-to") + 1] if "--redirect-to" in argv else ""}
		return type("Done", (), {"returncode": 0, "stdout": json.dumps(self.settings), "stderr": ""})()


class AdminBlockingTests(unittest.TestCase):
	"""The admin site's Blocking…: Reached from in its Apache config, the rest kept by Harbor itself"""
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.path = os.path.join(folder.name, "access-rules.json")
		self.blocked = os.path.join(folder.name, "blocked-ips.json")
		self.app = Flask(__name__)
		self.me = "185.150.199.37"
		self.started = []
		self.apache = Apache()
		nodes = [node for node in ast.parse(APP.read_text()).body
				 if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in NAMES or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in NAMES]
		subprocess = type("S", (), {"run": self.apache.run, "Popen": lambda *args, **kwargs: self.started.append(args), "DEVNULL": None, "SubprocessError": Exception})
		self.ns = {"os": os, "json": json, "re": re, "time": time, "urllib": urllib, "Path": Path, "ipaddress": ipaddress, "app": self.app, "request": request,
				   "jsonify": jsonify, "redirect": redirect, "threading": threading, "_geoip": FakeGeoip, "ACCESS_RULES": self.path,
				   "RULES_CACHE": {"mtime": None, "value": {}}, "BLOCKED_IPS": self.blocked, "BLOCKED_CACHE": {"mtime": None, "value": {}},
				   "FAIL_LOCK": threading.Lock(), "client_ip": lambda: self.me, "me": lambda: {"username": "admin"}, "require_admin": lambda: None,
				   "audit": lambda text: None, "HARBOR_COMMAND": "harbor", "ADMIN_SITE": "admin.example.com", "subprocess": subprocess,
				   "server_addresses": lambda: ["198.51.100.1"],
				   "error": lambda text, code=400, field=None: (jsonify(error=text, **({"field": field} if field else {})), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "access rules", "exec"), self.ns)

	def put(self, **rules):
		body = {"mode": "everywhere", "only": [], "countries": [], "continents": [], "allow": [], "block": [], **rules}
		with self.app.test_request_context(method="PUT", json=body, base_url="https://admin.example.com"):
			answer = self.ns["api_site_blocking"]("admin.example.com")
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_a_country_kept_out_and_one_always_allowed_let_in(self):
		self.assertEqual(self.put(countries=["RU"], allow=["198.51.100.0/24"])[1], 200)
		self.assertEqual(self.ns["country_refused"]("77.88.8.8"), "RU")
		self.assertTrue(self.ns["never_blocked"]("198.51.100.9"), "always allowed: neither its country nor failed sign-ins keep it out")
		self.assertEqual(self.ns["country_refused"]("185.150.199.37"), "")
		self.assertEqual(self.ns["country_refused"]("10.0.0.1"), "", "a country not known is let in")
		self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), "0o600")
		self.assertFalse([call for call in self.apache.calls if "--everyone" in call or "--allow" in call], "Reached from unchanged: its config not touched")

	def test_a_region_keeps_its_countries_out(self):
		self.put(continents=["AS"], countries=["CN", "RU"])
		self.assertEqual(self.ns["country_refused"]("203.0.113.5"), "CN")
		self.assertEqual(self.ns["access_rules"]()["countries"], ["RU"], "China is in Asia: not listed twice")

	def test_a_country_let_in_from_a_region_kept_out(self):
		answer, code = self.put(continents=["EU"], exempt=["DK"])
		self.assertEqual(code, 200)
		self.assertEqual(self.ns["country_refused"]("185.150.199.37"), "", "Denmark let in")
		self.assertEqual(self.ns["country_refused"]("77.88.8.8"), "RU")
		self.assertFalse(answer.get_json()["added_you"])
		self.assertEqual(self.ns["admin_blocking_rules"]()["exempt"], ["DK"])

	def test_these_addresses_only_drops_the_countries_kept_out(self):
		self.put(continents=["EU"])
		answer, code = self.put(mode="only", only=["185.150.199.37"], continents=["EU"], allow=["203.0.113.7"])
		self.assertEqual(code, 200)
		self.assertEqual((self.ns["access_rules"]()["continents"], self.ns["access_rules"]()["allow"]), ([], []),
		                 "a region still kept out would keep out the very addresses let in")
		self.assertEqual(self.ns["country_refused"]("185.150.199.37"), "")

	def test_never_rules_that_keep_out_the_administrator_setting_them(self):
		answer, code = self.put(continents=["EU"])
		self.assertEqual(code, 200)
		self.assertTrue(answer.get_json()["added_you"])
		self.assertEqual(self.ns["access_rules"]()["allow"], ["185.150.199.37"], "as Add mine adds it, not as 185.150.199.37/32")

	def test_these_addresses_only_in_the_admin_sites_config_with_your_own(self):
		answer, code = self.put(mode="only", only=["203.0.113.7"], response="page")
		self.assertEqual(code, 200)
		self.assertEqual(self.apache.settings, {"addresses": ["203.0.113.7", "185.150.199.37"], "response": "page", "target": ""})
		self.assertEqual(answer.get_json()["mode"], "only")
		self.put()
		self.assertEqual(self.apache.settings["addresses"], [], "everywhere again")

	def test_blocked_by_hand_kept_beside_those_blocked_after_failed_sign_ins(self):
		Path(self.blocked).write_text(json.dumps({"192.0.2.9": {"at": 1, "attempts": [{"at": 1, "username": "anna"}]}}))
		self.assertEqual(self.put(block=[{"address": "203.0.113.9", "reason": "Scans"}])[1], 200)
		kept = json.loads(Path(self.blocked).read_text())
		self.assertEqual(set(kept), {"192.0.2.9", "203.0.113.9"})
		self.assertEqual((kept["203.0.113.9"]["by"], kept["203.0.113.9"]["reason"]), ("admin", "Scans"))
		for address, field in (("198.51.100.1", "block"), ("203.0.113.0/24", "block"), ("185.150.199.37", "block")):
			answer, code = self.put(block=[{"address": address}])
			self.assertEqual((code, answer.get_json()["field"]), (400, field), address)

	def test_what_those_kept_out_get(self):
		self.put(countries=["RU"], response="redirect", target="https://www.example.org/")
		with self.app.test_request_context():
			answer = self.ns["kept_out_answer"]()
		self.assertEqual((answer.status_code, answer.location), (302, "https://www.example.org/"))
		answer, code = self.put(countries=["RU"], response="redirect", target="https://admin.example.com/")
		self.assertEqual((code, answer.get_json()["field"]), (400, "target"), "never round and round")
		self.put(countries=["RU"], response="notfound")
		with self.app.test_request_context():
			self.assertEqual(self.ns["kept_out_answer"]()[1], 404)

	def test_the_database_is_fetched_once_countries_are_kept_out(self):
		FakeGeoip.state = staticmethod(lambda: {"ready": False})
		self.addCleanup(setattr, FakeGeoip, "state", staticmethod(lambda: {"ready": True}))
		self.put(allow=["192.0.2.1"])
		self.assertEqual(self.started, [], "nothing to look up yet")
		self.put(countries=["RU"])
		self.assertTrue(self.started)


if __name__ == "__main__":
	unittest.main()
