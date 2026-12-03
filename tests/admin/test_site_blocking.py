"""A site's own Blocking, set by those given it: rules saved where lib/gate.py reads them, a country in a region kept
out not listed twice, never the address of the one setting them blocked, their own address let in with the rules
(always allowed past a country, or among these addresses only), and the site's Apache config changed only when it
gets its first rules, loses its last, or starts or stops showing the No access page"""
import ast
import ipaddress
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from flask import Flask, abort, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import geoip  # noqa: E402

APP = ROOT_DIR / "admin/app.py"
NAMES = ("BlockingError", "site_gate_rules", "has_blocking", "blocking_target", "parse_blocking", "blocking_answer", "fetch_geoip_when_needed",
		 "audit_blocking", "api_site_blocking", "MAX_ALLOWED", "KEPT_OUT")
PLACES = {"77.88.8.8": ("RU", "EU"), "185.150.199.37": ("DK", "EU")}


class FakeGeoip:
	COUNTRY_CODES = geoip.COUNTRY_CODES
	CONTINENTS = geoip.CONTINENTS
	countries = staticmethod(geoip.countries)

	@staticmethod
	def where(address):
		return PLACES.get(address, ("", ""))

	@staticmethod
	def state():
		return {"ready": True}


class Ran:
	def __init__(self):
		self.calls = []

	def run(self, argv, **kwargs):
		self.calls.append(argv)
		return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()


class SiteBlockingTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.folder = folder.name
		self.app = Flask(__name__)
		self.me = "185.150.199.37"
		self.may = True
		self.gated = False
		self.page = False
		self.ran = Ran()
		nodes = [node for node in ast.parse(APP.read_text()).body
				 if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in NAMES or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in NAMES]
		access = type("Access", (), {"can": staticmethod(lambda user, site, env, action: self.may and action == "blocking" and env in ("main", "test"))})
		subprocess = type("S", (), {"run": self.ran.run, "Popen": lambda *args, **kwargs: None, "DEVNULL": None, "SubprocessError": Exception})
		self.ns = {"os": os, "json": json, "re": __import__("re"), "urllib": __import__("urllib.parse"), "ipaddress": ipaddress, "app": self.app, "request": request, "jsonify": jsonify, "abort": abort,
				   "_geoip": FakeGeoip, "GATE_DIR": self.folder, "client_ip": lambda: self.me, "me": lambda: {"username": "anna"},
				   "access": access, "site_dirs": lambda: ["shop.example.com"], "target_arg": lambda site, data: data["target"],
				   "WEB_ROOT": "/var/www", "APACHE_SITES": self.folder, "NAME_RE": __import__("re").compile(r"^[a-z0-9.-]+$"),
				   "parse_prod": lambda root, target: {"PROD_FOLDER": "test-shop.example.com", "PROD_LOCAL_PATH": "/var/www/shop.example.com/_test", "PROD_TARGET": ""}, "ADMIN_SITE": "admin.example.com",
				   "site_gated": lambda site: self.gated, "site_gate_page": lambda site: self.page, "audit": lambda text: None, "HARBOR_COMMAND": "harbor", "subprocess": subprocess,
				   "error": lambda text, code=400, field=None: (jsonify(error=text, **({"field": field} if field else {})), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "site blocking", "exec"), self.ns)

	def put(self, site="shop.example.com", env="", **rules):
		body = {"countries": [], "continents": [], "allow": [], "block": [], **rules}
		with self.app.test_request_context(method="PUT", json=body, query_string={"target": env} if env else {}):
			try:
				answer = self.ns["api_site_blocking"](site)
			except Exception as exc:  # abort
				return None, getattr(exc, "code", 500)
			return answer if isinstance(answer, tuple) else (answer, 200)

	def saved(self):
		return json.loads(Path(self.folder, "shop.example.com.json").read_text())

	def test_saved_and_the_site_kept_to_them_once(self):
		answer, code = self.put(continents=["AS"], countries=["CN", "RU"], block=[{"address": " 198.51.100.7 ", "reason": "Scans"}])
		self.assertEqual(code, 200)
		self.assertEqual(self.saved()["countries"], ["RU"], "China is in Asia")
		self.assertEqual(self.saved()["block"], [{"address": "198.51.100.7", "reason": "Scans"}])
		self.assertEqual(oct(os.stat(Path(self.folder, "shop.example.com.json")).st_mode & 0o777), "0o644", "read by Apache's www-data")
		self.assertEqual(self.ran.calls, [["/usr/bin/python3", "harbor", "site", "gate", "shop.example.com"]])
		self.gated = self.page = True
		self.put(countries=["RU"])
		self.assertEqual(len(self.ran.calls), 1, "already kept to its rules: Apache not touched")
		self.put(countries=["RU"], response="forbidden")
		self.assertEqual(len(self.ran.calls), 2, "the No access page no longer shown: its config changed")
		self.put()
		self.assertEqual(self.ran.calls[-1][-1], "--off", "no rules left")

	def test_a_country_let_in_from_a_region_kept_out(self):
		answer, code = self.put(continents=["EU"], exempt=["DK", "CN"])
		self.assertEqual(code, 200)
		self.assertEqual(self.saved()["exempt"], ["DK"], "China is not in a region kept out")
		self.assertFalse(answer.get_json()["added_you"], "Denmark let in: their own address need not be")
		self.assertEqual(self.saved()["allow"], [])
		self.assertEqual(self.put(continents=["EU"], exempt=["XX"])[1], 400)

	def test_their_own_address_always_allowed_never_blocked(self):
		answer, code = self.put(continents=["EU"])
		self.assertTrue(answer.get_json()["added_you"])
		self.assertEqual(self.saved()["allow"], ["185.150.199.37"])
		answer, code = self.put(block=[{"address": "185.150.199.0/24"}])
		self.assertEqual((code, answer.get_json()["field"]), (400, "block"))

	def test_their_own_address_let_in_when_its_country_is_not_known_yet(self):
		self.me = "93.184.216.34"
		answer, code = self.put(continents=["EU"])
		self.assertTrue(answer.get_json()["added_you"], "no database yet: once fetched, it may be in a region kept out")
		self.assertEqual(self.saved()["allow"], ["93.184.216.34"])
		self.assertFalse(self.put(block=[{"address": "198.51.100.7"}])[0].get_json()["added_you"], "no country kept out: not needed")

	def test_an_environment_on_this_server_has_its_own(self):
		self.assertEqual(self.put(env="test", countries=["RU"])[1], 404, "no Apache site of its own yet")
		Path(self.folder, "test-shop.example.com.conf").write_text("")
		self.assertEqual(self.put(env="test", countries=["RU"])[1], 200)
		self.assertEqual(json.loads(Path(self.folder, "test-shop.example.com.json").read_text())["countries"], ["RU"])
		self.assertEqual(self.ran.calls[-1][-1], "test-shop.example.com")
		self.assertFalse(Path(self.folder, "shop.example.com.json").exists(), "the main site's own are not touched")

	def test_what_those_kept_out_get(self):
		self.put(countries=["RU"], response="redirect", target="https://www.example.org/")
		self.assertEqual((self.saved()["response"], self.saved()["target"]), ("redirect", "https://www.example.org/"))
		answer, code = self.put(countries=["RU"], response="redirect", target="https://shop.example.com/")
		self.assertEqual((code, answer.get_json()["field"]), (400, "target"), "never round and round")
		self.assertEqual(self.put(countries=["RU"], response="redirect", target="javascript:alert(1)")[1], 400)
		self.put(countries=["RU"], response="notfound", target="https://www.example.org/")
		self.assertEqual((self.saved()["response"], self.saved()["target"]), ("notfound", ""))

	def test_these_addresses_only_with_their_own_among_them(self):
		answer, code = self.put(mode="only", only=["203.0.113.0/24"])
		self.assertEqual(code, 200)
		self.assertTrue(answer.get_json()["added_you"])
		self.assertEqual(self.saved()["only"], ["203.0.113.0/24", "185.150.199.37"])
		self.put(mode="only", only=["203.0.113.0/24"], countries=["RU"], block=[{"address": "185.150.199.0/24"}])
		self.assertEqual((self.saved()["countries"], self.saved()["block"]), ([], []), "only what the way chosen uses is kept")
		self.put(countries=["RU"], only=["203.0.113.0/24"])
		self.assertEqual(self.saved()["only"], [])
		self.assertEqual(self.ran.calls[-1][-1], "shop.example.com", "kept to its rules, though it keeps no country out")
		self.assertEqual(self.put(mode="only", only=["office"])[0].get_json()["field"], "only")

	def test_only_with_blocking_on_a_site_here(self):
		self.may = False
		self.assertEqual(self.put(countries=["RU"])[1], 403)
		self.may = True
		self.assertEqual(self.put(site="../etc")[1], 404)
		self.assertEqual(self.put(allow=["office"])[1], 400)


if __name__ == "__main__":
	unittest.main()
