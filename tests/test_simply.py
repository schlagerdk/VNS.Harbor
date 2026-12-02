"""Simply.com (lib/simply.py): the account, its records as Cloudflare takes them, and a domain's DNS moved to Cloudflare"""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error

ROOT_DIR = Path(__file__).resolve().parents[1]


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, ROOT_DIR / path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


simply = load("simply_under_test", "lib/simply.py")
cloudflare = load("cloudflare_for_simply", "lib/cloudflare.py")
ZONE = "0" * 31 + "1"


class Answer(io.BytesIO):
	def __enter__(self):
		return self

	def __exit__(self, *args):
		return False


class FakeSimply:
	"""Answers as Simply.com's API does, and keeps what it was asked"""
	def __init__(self, records=(), dnssec=(), servers=("ns1.simply.com", "ns2.simply.com", "ns3.simply.com")):
		self.asked = []
		self.records = list(records)
		self.dnssec = list(dnssec)
		self.servers = list(servers)

	def __call__(self, request, timeout=None):
		method, path = request.get_method(), request.full_url.removeprefix(simply.API)
		self.asked.append((method, path, dict(request.header_items()), json.loads(request.data) if request.data else None))
		if path == "/my/products/":
			body = {"products": [{"object": "example.dk", "name": "example.dk", "domain": {"name": "example.dk", "name_idn": "example.dk", "managed": True},
				"servers": {"nameservers": self.servers}}, {"object": "gone.dk", "name": "gone.dk", "cancelled": True}]}
		elif path.endswith("/dns/records/"):
			body = {"records": self.records} if method == "GET" else {"record": {"id": 99}}
		elif path.endswith("/registry/dnssec/"):
			body = {"dnssec_keys": self.dnssec} if method == "GET" else None
		elif path.endswith("/registry/nameservers/"):
			body = {"nameservers": self.servers} if method == "GET" else None
		else:
			raise AssertionError(path)
		return Answer(json.dumps(body).encode() if body is not None else b"")


class FakeCloudflare:
	def __init__(self, records=(), refuse=()):
		self.made = []
		self.records = list(records)
		self.refuse = refuse

	def __call__(self, request, timeout=None):
		method = request.get_method()
		if method == "POST":
			body = json.loads(request.data)
			if body["type"] in self.refuse:
				return Answer(json.dumps({"success": False, "errors": [{"message": "no"}]}).encode())
			self.made.append(body)
			return Answer(json.dumps({"success": True, "result": {"id": "a" * 32}}).encode())
		return Answer(json.dumps({"success": True, "result": self.records, "result_info": {"total_pages": 1}}).encode())


ZONE_INFO = {"id": ZONE, "name": "example.dk", "name_servers": ["sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"]}
RECORDS = [
	{"record_id": 1, "type": "A", "name": "@", "data": "192.0.2.10", "ttl": 3600},
	{"record_id": 2, "type": "CNAME", "name": "www", "data": "example.dk.", "ttl": 3600},
	{"record_id": 3, "type": "MX", "name": "@", "data": "mail.example.com", "priority": 10, "ttl": 3600},
	{"record_id": 4, "type": "TXT", "name": "@", "data": "v=spf1 mx -all", "ttl": 3600},
	{"record_id": 5, "type": "SRV", "name": "_sip._tcp", "data": "5 5060 sip.example.com", "priority": 10, "ttl": 3600},
	{"record_id": 6, "type": "CAA", "name": "@", "data": '0 issue "letsencrypt.org"', "ttl": 3600},
	{"record_id": 7, "type": "NS", "name": "@", "data": "ns1.simply.com", "ttl": 3600},
	{"record_id": 8, "type": "SOA", "name": "@", "data": "ns1.simply.com. hostmaster.simply.com. 1 2 3 4 5", "ttl": 3600},
	{"record_id": 9, "type": "TLSA", "name": "_25._tcp.mail", "data": "3 1 1 abc", "ttl": 3600},
	{"record_id": 10, "type": "ALIAS", "name": "", "data": "target.example.net", "ttl": 30},
]


class SimplyTests(unittest.TestCase):
	def test_the_key_is_checked_kept_for_root_and_never_shown(self):
		with self.assertRaises(ValueError):
			simply.validate({"key": "short"})
		kept = simply.validate({"key": "k" * 40})
		self.assertEqual(simply.validate({"key": ""}, kept), kept)
		self.assertEqual(simply.shown(kept), {"configured": True})
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "simply.json"
			simply.save(kept, path)
			self.assertEqual(path.stat().st_mode & 0o777, 0o600)
			self.assertEqual(simply.load(path), kept)

	def test_it_logs_in_with_a_bearer_key(self):
		fake = FakeSimply()
		self.assertEqual(simply.verify({"key": "k" * 40}, opener=fake), 1)
		self.assertEqual(fake.asked[0][2]["Authorization"], "Bearer " + "k" * 40)
		self.assertEqual(simply.products({"key": "k" * 40}, opener=fake)[0]["name_servers"], ["ns1.simply.com", "ns2.simply.com", "ns3.simply.com"])

	def test_simply_com_saying_no_is_said(self):
		def refuse(request, timeout=None):
			raise urllib.error.HTTPError(request.full_url, 409, "Conflict", {}, io.BytesIO(b'{"error": "Domain is locked"}'))
		with self.assertRaisesRegex(simply.SimplyError, "409: Domain is locked"):
			simply.set_name_servers({"key": "k" * 40}, "example.dk", ["a.example.com", "b.example.com"], opener=refuse)

	def test_name_servers_of_simply_com(self):
		self.assertTrue(simply.keeps_dns(["ns1.simply.com", "ns2.simply.com."]))
		self.assertFalse(simply.keeps_dns(["sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"]))
		self.assertFalse(simply.keeps_dns(["ns1.notsimply.com"]))
		self.assertFalse(simply.keeps_dns([]))

	def test_records_as_cloudflare_takes_them(self):
		make, there, left = simply.plan(RECORDS, [], "example.dk")
		by_type = {body["type"] + " " + body["name"]: body for body in make}
		self.assertEqual(by_type["A example.dk"], {"type": "A", "name": "example.dk", "content": "192.0.2.10", "ttl": 3600, "proxied": False})
		self.assertEqual(by_type["CNAME www.example.dk"]["content"], "example.dk")
		self.assertEqual(by_type["MX example.dk"]["priority"], 10)
		self.assertEqual(by_type["TXT example.dk"]["content"], '"v=spf1 mx -all"')
		self.assertEqual(by_type["SRV _sip._tcp.example.dk"]["data"], {"priority": 10, "weight": 5, "port": 5060, "target": "sip.example.com"})
		self.assertEqual(by_type["CAA example.dk"]["data"], {"flags": 0, "tag": "issue", "value": "letsencrypt.org"})
		# ALIAS at the zone itself is Cloudflare's flattened CNAME; a TTL under Cloudflare's least is raised to it
		self.assertEqual(by_type["CNAME example.dk"]["ttl"], 60)
		# The zone's NS and SOA are Cloudflare's own: neither made nor said to be left out; TLSA has no place there
		self.assertNotIn("NS example.dk", by_type)
		self.assertEqual([item["type"] for item in left], ["TLSA"])
		self.assertEqual(there, [])

	def test_records_cloudflare_has_already_are_not_made_again(self):
		have = [{"type": "A", "name": "example.dk", "content": "192.0.2.10"}, {"type": "TXT", "name": "example.dk", "content": '"v=spf1 mx -all"'},
			{"type": "MX", "name": "example.dk", "content": "mail.example.com."}]
		make, there, _left = simply.plan(RECORDS, have, "example.dk")
		self.assertEqual(sorted(body["type"] for body in there), ["A", "MX", "TXT"])
		self.assertNotIn("A", [body["type"] for body in make if body["name"] == "example.dk" and body.get("content") == "192.0.2.10"])

	def test_a_move_makes_the_records_then_dnssec_off_then_the_name_servers(self):
		fake = FakeSimply(records=RECORDS, dnssec=[{"type": "ds", "data": "12345 13 2 abc"}])
		cf = FakeCloudflare()
		said = []
		done = simply.move_to_cloudflare({"key": "k" * 40}, cloudflare, {"token": "t" * 40}, ZONE_INFO, step=said.append, opener=fake, cf_opener=cf)
		self.assertEqual(done["made"], len(cf.made))
		self.assertTrue(done["dnssec"])
		calls = [(method, path) for method, path, _headers, _body in fake.asked]
		self.assertLess(calls.index(("DELETE", "/my/products/example.dk/registry/dnssec/")), calls.index(("PUT", "/my/products/example.dk/registry/nameservers/")))
		self.assertEqual(fake.asked[-1][3], {"nameservers": ["sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"]})
		self.assertEqual(len(said), 3)

	def test_no_dnssec_is_left_alone(self):
		fake = FakeSimply(records=RECORDS[:1])
		simply.move_to_cloudflare({"key": "k" * 40}, cloudflare, {"token": "t" * 40}, ZONE_INFO, opener=fake, cf_opener=FakeCloudflare())
		self.assertNotIn("DELETE", [method for method, *_rest in fake.asked])

	def test_name_servers_are_not_moved_while_a_record_is_missing_in_cloudflare(self):
		fake = FakeSimply(records=RECORDS)
		with self.assertRaisesRegex(simply.SimplyError, "name servers are not moved"):
			simply.move_to_cloudflare({"key": "k" * 40}, cloudflare, {"token": "t" * 40}, ZONE_INFO, opener=fake, cf_opener=FakeCloudflare(refuse=("MX",)))
		self.assertNotIn("PUT", [method for method, *_rest in fake.asked])

	def test_a_domain_not_in_the_account_is_said(self):
		with self.assertRaisesRegex(ValueError, "not in the Simply.com account"):
			simply.move_to_cloudflare({"key": "k" * 40}, cloudflare, {"token": "t" * 40}, {**ZONE_INFO, "name": "other.dk"}, opener=FakeSimply(), cf_opener=FakeCloudflare())

	def test_cloudflare_records_as_simply_com_takes_them(self):
		have = [{"type": "A", "name": "example.dk", "content": "192.0.2.10", "ttl": 1, "proxied": True},
			{"type": "TXT", "name": "example.dk", "content": '"v=spf1 " "mx -all"', "ttl": 300},
			{"type": "MX", "name": "example.dk", "content": "mail.example.com", "priority": 10, "ttl": 1},
			{"type": "SRV", "name": "_sip._tcp.example.dk", "data": {"priority": 10, "weight": 5, "port": 5060, "target": "sip.example.com"}, "ttl": 1},
			{"type": "NS", "name": "example.dk", "content": "sofia.ns.cloudflare.com", "ttl": 1},
			{"type": "PTR", "name": "1.example.dk", "content": "host.example.dk", "ttl": 1}]
		make, there, left = simply.plan_back(have, [{"type": "MX", "name": "@", "data": "mail.example.com", "priority": 10}], "example.dk")
		by_type = {body["type"]: body for body in make}
		# The origin's address, not the proxy's; Cloudflare's Auto TTL an hour; names as Simply.com writes them (@, the part before)
		self.assertEqual(by_type["A"], {"type": "A", "name": "@", "ttl": 3600, "data": "192.0.2.10"})
		self.assertEqual(by_type["TXT"]["data"], "v=spf1 mx -all")
		self.assertEqual(by_type["SRV"], {"type": "SRV", "name": "_sip._tcp", "ttl": 3600, "data": "5 5060 sip.example.com", "priority": 10})
		self.assertEqual([body["type"] for body in there], ["MX"])
		self.assertEqual([item["type"] for item in left], ["PTR"])

	def test_names_are_written_whole_where_simply_com_writes_them_so(self):
		make, _there, _left = simply.plan_back([{"type": "A", "name": "www.example.dk", "content": "192.0.2.10", "ttl": 1}],
			[{"type": "A", "name": "example.dk", "data": "192.0.2.9"}], "example.dk")
		self.assertEqual(make[0]["name"], "www.example.dk")

	def test_a_move_back_makes_the_records_then_dnssec_off_then_simply_com_name_servers(self):
		fake = FakeSimply(records=[], dnssec=[{"type": "ds", "data": "2371 13 2 abc"}], servers=("sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"))
		cf = FakeCloudflare(records=[{"id": "b" * 32, "type": "A", "name": "example.dk", "content": "192.0.2.10", "ttl": 1}])
		done = simply.move_to_simply({"key": "k" * 40}, cloudflare, {"token": "t" * 40}, ZONE_INFO, opener=fake, cf_opener=cf)
		calls = [(method, path) for method, path, _headers, _body in fake.asked]
		made = calls.index(("POST", "/my/products/example.dk/dns/records/"))
		self.assertLess(made, calls.index(("DELETE", "/my/products/example.dk/registry/dnssec/")))
		self.assertLess(calls.index(("DELETE", "/my/products/example.dk/registry/dnssec/")), calls.index(("PUT", "/my/products/example.dk/registry/nameservers/")))
		self.assertEqual(fake.asked[-1][3], {"nameservers": ["ns1.simply.com", "ns2.simply.com", "ns3.simply.com"]})
		self.assertEqual(done["made"], 1)

	def test_records_at_simply_com_are_shown_as_cloudflare_s(self):
		shown = {item["type"]: item for item in (simply.shown_record(record, "example.dk") for record in RECORDS)}
		self.assertEqual(shown["A"], {"id": "1", "type": "A", "name": "example.dk", "content": "192.0.2.10", "priority": None, "ttl": 3600,
			"proxied": False, "proxiable": False, "data": None, "readonly": False})
		self.assertEqual(shown["CNAME"]["name"], "www.example.dk")
		self.assertEqual(shown["TXT"]["content"], '"v=spf1 mx -all"')
		self.assertEqual(shown["SRV"]["data"], {"priority": 10, "weight": 5, "port": 5060, "target": "sip.example.com"})
		self.assertEqual(shown["CAA"]["data"], {"flags": 0, "tag": "issue", "value": "letsencrypt.org"})
		# A type Harbor's dialog has not is shown only
		self.assertTrue(shown["TLSA"]["readonly"])
		self.assertTrue(shown["ALIAS"]["readonly"])
		# The domain's own name servers are Simply.com's to keep
		self.assertTrue(shown["NS"]["readonly"])
		self.assertFalse(simply.shown_record({"record_id": 11, "type": "NS", "name": "sub", "data": "ns.example.com"}, "example.dk")["readonly"])

	def test_a_record_from_harbor_s_dialog_is_written_as_simply_com_takes_it(self):
		checked = cloudflare.record_body({"type": "TXT", "name": "@", "content": "hello world", "ttl": 1}, "example.dk", True)
		self.assertEqual(simply.simply_body(checked, "example.dk"), {"type": "TXT", "name": "@", "ttl": 3600, "data": "hello world"})
		checked = cloudflare.record_body({"type": "MX", "name": "@", "content": "mx.example.com", "priority": 20, "ttl": 300}, "example.dk", True)
		self.assertEqual(simply.simply_body(checked, "example.dk"), {"type": "MX", "name": "@", "ttl": 300, "data": "mx.example.com", "priority": 20})
		# Names written whole where Simply.com writes them so
		self.assertTrue(simply.writes_full_names([{"name": "www.example.dk"}], "example.dk"))
		self.assertFalse(simply.writes_full_names([{"name": "@"}, {"name": "www"}], "example.dk"))

	def test_a_ds_record_is_put_at_the_registry(self):
		fake = FakeSimply()
		simply.add_ds({"key": "k" * 40}, "example.dk", "2371 13 2 ABCDEF0123", opener=fake)
		self.assertEqual(fake.asked[-1][:2], ("POST", "/my/products/example.dk/registry/dnssec/"))
		self.assertEqual(fake.asked[-1][3], {"type": "ds", "data": "2371 13 2 ABCDEF0123"})
		with self.assertRaises(ValueError):
			simply.add_ds({"key": "k" * 40}, "example.dk", "not a ds", opener=fake)

	def test_a_record_is_locked_and_opened_for_users(self):
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "simply-locks.json"
			self.assertFalse(simply.is_locked(simply.load_locks(path), "example.dk", 5))
			simply.set_lock(path, "Example.dk", 5, True)
			self.assertTrue(simply.is_locked(simply.load_locks(path), "example.dk", "5"))
			simply.set_lock(path, "example.dk", 5, False)
			self.assertEqual(simply.load_locks(path), {})
			with self.assertRaises(ValueError):
				simply.set_lock(path, "example.dk", "../x", True)


if __name__ == "__main__":
	unittest.main()
