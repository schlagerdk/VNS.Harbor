"""Rspamd's latest messages say which of Harbor's servers sent each (1.0.149): by the addresses Servers has for it, a
Windows server's share, and what <its name>.<the admin's domain> points to; this server by its own name"""
import ast
import json
from pathlib import Path
import socket
import tempfile
import time
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


class SenderNameTests(unittest.TestCase):
	def test_each_address_by_its_servers_name(self):
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "servers.json"
			path.write_text(json.dumps({
				"prod-01": {"host": "prod-01", "public": "203.0.113.45"},
				"old-prod-01": {"kind": "windows", "share": "//10.0.0.10/d$/web_server"},
				"broken": "not a server"}))
			resolved = {"prod-01": "10.0.0.20", "old-prod-01.example.com": "203.0.113.37", "harbor.example.com": "203.0.113.41",
			            "harbor": "10.0.0.5"}

			def lookup(name):
				if name not in resolved:
					raise socket.gaierror(name)
				return resolved[name]
			path.write_text(json.dumps({**json.loads(path.read_text()), "mailcow": {"host": "10.0.0.100"}}))
			ns = {"json": json, "time": time, "re": __import__("re"), "secrets": __import__("secrets"), "HARBOR_SERVERS": str(path), "ADMIN_SITE": "harbor.example.com",
			      "SENDER_NAMES": {"until": 0, "names": {}},
			      "socket": type("FakeSocket", (), {"gethostbyname": staticmethod(lookup), "gethostname": staticmethod(lambda: "harbor")})}
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "sender_names"]
			exec(compile(ast.Module(body=nodes, type_ignores=[]), "sender names", "exec"), ns)
			names = ns["sender_names"]()
		self.assertEqual(names["203.0.113.45"], "prod-01")
		self.assertEqual(names["10.0.0.20"], "prod-01")
		self.assertEqual(names["203.0.113.37"], "old-prod-01", "by <name>.<the admin's domain>")
		self.assertEqual(names["10.0.0.10"], "old-prod-01", "a Windows server by its share")
		self.assertEqual(names["203.0.113.41"], "harbor", "this server")
		self.assertNotIn("prod-01", names, "names are not addresses")
		self.assertEqual(names["10.0.0.100"], "mailcow")

	def test_a_wildcard_in_the_domain_names_no_server(self):
		"""*.example.com pointing to one server: mailcow.example.com answered with prod-01's address, and prod-01's mail
		was said to come from mailcow (1.0.149). A name every name under the domain gets is no server's"""
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "servers.json"
			path.write_text(json.dumps({"mailcow": {"host": "10.0.0.100"}, "old-prod-01": {"kind": "windows"}}))

			def lookup(name):
				if name.endswith(".example.com") and name != "old-prod-01.example.com":
					return "203.0.113.45"
				if name == "old-prod-01.example.com":
					return "203.0.113.37"
				if name == "10.0.0.100":
					return name
				raise socket.gaierror(name)
			ns = {"json": json, "time": time, "re": __import__("re"), "secrets": __import__("secrets"), "HARBOR_SERVERS": str(path), "ADMIN_SITE": "harbor.example.com",
			      "SENDER_NAMES": {"until": 0, "names": {}},
			      "socket": type("FakeSocket", (), {"gethostbyname": staticmethod(lookup), "gethostname": staticmethod(lambda: "linux-01")})}
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "sender_names"]
			exec(compile(ast.Module(body=nodes, type_ignores=[]), "sender names", "exec"), ns)
			names = ns["sender_names"]()
		self.assertNotIn("203.0.113.45", names, "the wildcard's address is no server's")
		self.assertEqual(names["203.0.113.37"], "old-prod-01", "a name of its own still counts")
		self.assertEqual(names["10.0.0.100"], "mailcow")


	def test_an_address_several_servers_have_names_none_but_the_mail_server(self):
		"""Behind a NAT many servers go out through one address: Harbor Master's mail was said to come from sql-02, the
		first in Servers with it. Such an address names none of them; the mail server's own address is its"""
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "servers.json"
			path.write_text(json.dumps({"sql-02": {"host": "10.0.0.22", "public": "203.0.113.30"},
			                            "linux-02": {"host": "10.0.0.16", "public": "203.0.113.30"},
			                            "mail-01": {"host": "10.0.0.100", "public": "203.0.113.31", "mailcow": True},
			                            "web-01": {"host": "10.0.0.23", "public": "203.0.113.31"}}))

			def lookup(name):
				if re.fullmatch(r"[0-9.]+", name):
					return name
				raise socket.gaierror(name)
			re = __import__("re")
			ns = {"json": json, "time": time, "re": re, "secrets": __import__("secrets"), "HARBOR_SERVERS": str(path), "ADMIN_SITE": "harbor.example.com",
			      "SENDER_NAMES": {"until": 0, "names": {}},
			      "socket": type("FakeSocket", (), {"gethostbyname": staticmethod(lookup), "gethostname": staticmethod(lambda: "harbor")})}
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "sender_names"]
			exec(compile(ast.Module(body=nodes, type_ignores=[]), "sender names", "exec"), ns)
			names = ns["sender_names"]()
		self.assertEqual(names["203.0.113.30"], "", "shared: no guess")
		self.assertEqual(names["203.0.113.31"], "mail-01", "the mail server's own")
		self.assertEqual(names["10.0.0.22"], "sql-02")


	def test_by_the_one_a_record_of_its_address_in_the_admins_zone(self):
		"""A server Servers does not have (another Harbor's): named by the one A record of its address in the admin's
		domain in Cloudflare (prod-01.example.com); sites point to their server by CNAME, and are not taken"""
		records = [{"type": "A", "name": "prod-01.example.com", "content": "203.0.113.45"},
		           {"type": "CNAME", "name": "shop.example.com", "content": "prod-01.example.com"},
		           {"type": "A", "name": "example.com", "content": "203.0.113.50"},
		           {"type": "A", "name": "a.example.com", "content": "203.0.113.60"}, {"type": "A", "name": "b.example.com", "content": "203.0.113.60"},
		           {"type": "A", "name": "deep.site.example.com", "content": "203.0.113.70"}]
		cloudflare = type("FakeCloudflare", (), {"CloudflareError": Exception, "load": staticmethod(lambda: {"token": "x"}),
		                                         "records": staticmethod(lambda settings, zone: records)})
		ns = {"time": time, "_cloudflare": cloudflare, "ADMIN_SITE": "harbor.example.com", "CLOUDFLARE_NAMES": {"until": 0, "names": {}},
		      "cloudflare_zones": lambda settings: [{"id": "z1", "name": "example.com"}], "app": type("App", (), {"logger": type("L", (), {"exception": staticmethod(lambda *a: None)})})}
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cloudflare_names"]
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "cloudflare names", "exec"), ns)
		self.assertEqual(ns["cloudflare_names"](), {"203.0.113.45": "prod-01"})


	def test_each_servers_system(self):
		"""Windows or Linux by what Servers has (a Windows server is its kind); this server is Linux; one Servers does
		not have is not known (1.0.149)"""
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "servers.json"
			path.write_text(json.dumps({"prod-01": {"host": "prod-01"}, "old-prod-01": {"kind": "windows"}, "broken": []}))
			ns = {"json": json, "HARBOR_SERVERS": str(path), "socket": type("S", (), {"gethostname": staticmethod(lambda: "harbor.example.com")})}
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "server_systems"]
			exec(compile(ast.Module(body=nodes, type_ignores=[]), "server systems", "exec"), ns)
			self.assertEqual(ns["server_systems"](), {"prod-01": "linux", "old-prod-01": "windows", "harbor": "linux"})


	def test_a_system_told_by_its_web_server(self):
		"""A sender Servers does not have (one only Cloudflare names): Windows when its web server is IIS, Linux when
		Apache, nginx and the like; not known when it does not say or does not answer (1.0.149)"""
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "system_by_web_server"]
		answers = {"203.0.113.37": "Microsoft-IIS/10.0", "203.0.113.38": "Microsoft-HTTPAPI/2.0", "203.0.113.45": "Apache/2.4.66 (Ubuntu)",
		           "203.0.113.46": "nginx", "203.0.113.47": "", "203.0.113.48": None}

		class Answer:
			def __init__(self, address):
				self.server = answers[address]

			def getheader(self, name, default=None):
				return self.server if name == "Server" and self.server is not None else default

		def ask(address):
			if answers[address] is None:
				raise OSError("no answer")
			return Answer(address)
		ns = {"re": __import__("re")}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "system", "exec"), ns)
		self.assertEqual({address: ns["system_by_web_server"](address, ask) for address in answers},
		                 {"203.0.113.37": "windows", "203.0.113.38": "windows", "203.0.113.45": "linux", "203.0.113.46": "linux",
		                  "203.0.113.47": "", "203.0.113.48": ""})



class VisitorAddressTests(unittest.TestCase):
	def test_an_ipv6_line_is_blocked_as_the_list_gives_it(self):
		"""Block /64 sent the visitor's /64 (2001:db8:1:2::/64), and the admin said Not an IP address"""
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "visitor_address"]
		ns = {"ipaddress": __import__("ipaddress")}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "visitor", "exec"), ns)
		check = ns["visitor_address"]
		self.assertEqual(check("2001:db8:1:2::/64"), "2001:db8:1:2::/64")
		self.assertEqual(check(" 192.0.2.44 "), "192.0.2.44")
		self.assertEqual(check("2001:DB8::1"), "2001:db8::1")
		self.assertEqual(check("192.0.2.44/32"), "192.0.2.44/32")
		for wrong in ("2001:db8::/48", "192.0.2.0/24", "x", ""):
			with self.assertRaises(ValueError):
				check(wrong)


class ServerPickerTests(unittest.TestCase):
	def test_a_mail_server_is_no_place_for_a_site(self):
		"""The mail server (mailcow there) was offered for a new environment (1.0.149): a mail server is never offered for
		a site, an environment or a move, used by Mail or not yet"""
		from flask import Flask, jsonify
		import sys
		from types import SimpleNamespace
		sys.path.insert(0, str(APP.parents[1]))
		kept = {"linux-02": {"host": "10.0.0.16", "user": "root", "port": 22}, "mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True},
		        "mail-02": {"host": "10.0.0.101", "user": "root", "port": 22, "mailcow": True}, "sql-01": {"host": "10.0.0.21", "user": "root", "port": 22, "no_web": True}}
		app = Flask(__name__)
		ns = {"jsonify": jsonify, "learnt_servers": lambda: kept, "me": lambda: {"role": "admin"},
		      "access": SimpleNamespace(is_admin=lambda user: True)}
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_servers_kept"]
		for node in nodes:
			node.decorator_list = []
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "kept", "exec"), ns)
		with app.app_context():
			found = ns["api_servers_kept"]().json["servers"]
		self.assertEqual([item["name"] for item in found], ["linux-02"])


if __name__ == "__main__":
	unittest.main()


class SubjectSenderTests(unittest.TestCase):
	"""Harbor's own mail named by the server its subject starts with (1.0.201): the master's test was shown as sql-02's,
	whose public address Servers had as the one the master goes out on, and sql-02's own as the router's NAT address"""

	def lifted(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "sender_by_subject"]
		ns = {"re": __import__("re")}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "sender by subject", "exec"), ns)
		return ns["sender_by_subject"]

	def test_by_the_subjects_server_where_harbor_sent_it(self):
		named = self.lifted()
		known = {"names": {"harbor": "harbor", "sql-02": "sql-02"}, "sender": "harbor@example.com"}
		self.assertEqual(named({"subject": "[harbor] ✅ Test from Harbor", "from": "harbor@example.com"}, known), "harbor")
		self.assertEqual(named({"subject": "[sql-02] TEST: server health", "from": "Harbor <harbor@example.com>"}, known), "sql-02")
		self.assertEqual(named({"subject": "[SQL-02.example.com] Usage", "from": "harbor@example.com"}, known), "sql-02")
		# Not Harbor's: another sender, a server Harbor does not have, no tag
		self.assertEqual(named({"subject": "[sql-02] hello", "from": "someone@example.org"}, known), "")
		self.assertEqual(named({"subject": "[shop] Order 12", "from": "harbor@example.com"}, known), "")
		self.assertEqual(named({"subject": "Order 12", "from": "harbor@example.com"}, known), "")
		self.assertEqual(named({"subject": "[harbor] x", "from": "harbor@example.com"}, {**known, "sender": ""}), "")


class NetworkNameTests(unittest.TestCase):
	def test_an_address_by_what_network_says_it_is(self):
		"""Rspamd showed 185.150.199.37 as an address, though Network has it as old-prod-01: what Network writes (or
		forwards to one server it knows) names an address none of Harbor's servers does"""
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "network.json"
			path.write_text(json.dumps({"networks": [], "addresses": [
				{"ip": "203.0.113.37", "name": "old-prod-01", "forward": "10.0.0.10"},
				{"ip": "203.0.113.41", "name": "", "forward": "10.0.0.16"},
				# Several forwards with their names on one address (a NAT): none of them
				{"ip": "203.0.113.34", "name": "harbor", "forward": "10.0.0.5"},
				{"ip": "203.0.113.34", "name": "pve01", "forward": "10.0.0.110"},
				{"ip": "203.0.113.42", "name": "", "forward": "10.0.0.99"},
				{"ip": "203.0.113.50", "last": "203.0.113.52", "name": "spare"}]}))
			import importlib.util
			spec = importlib.util.spec_from_file_location("vns_network", APP.parents[1] / "lib/network.py")
			network = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(network)
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "network_names"]
			ns = {"_network": network, "NETWORK": str(path), "network_known": lambda: {"10.0.0.16": [{"name": "linux-02", "source": "servers"}]}}
			exec(compile(ast.Module(body=nodes, type_ignores=[]), "network_names", "exec"), ns)
			self.assertEqual(ns["network_names"](), {"203.0.113.37": "old-prod-01", "203.0.113.41": "linux-02"})
		# Rspamd's answer takes them, after Harbor's own names
		source = APP.read_text()
		answer = source[source.index("def api_mail_rspamd("):] if "def api_mail_rspamd(" in source else source
		self.assertIn("for ip, name in network_names().items():\n            if not names.get(ip):\n                names[ip] = name", answer)
