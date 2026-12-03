"""A domain's records as a zone file (lib/zonefile.py): written for Export, read back for Import as record_body takes them"""
import importlib.util
from pathlib import Path
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, ROOT_DIR / path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


zonefile = load("zonefile_under_test", "lib/zonefile.py")
cloudflare = load("cloudflare_for_zonefile", "lib/cloudflare.py")

RECORDS = [
	{"type": "A", "name": "shop.dk", "content": "203.0.113.10", "ttl": 1, "proxied": True},
	{"type": "CNAME", "name": "www.shop.dk", "content": "shop.dk", "ttl": 3600, "proxied": False},
	{"type": "MX", "name": "shop.dk", "content": "mx.example.com", "priority": 10, "ttl": 3600},
	{"type": "TXT", "name": "shop.dk", "content": '"v=spf1 mx -all"', "ttl": 300},
	{"type": "TXT", "name": "dkim._domainkey.shop.dk", "content": '"' + "k" * 300 + '"', "ttl": 300},
	{"type": "SRV", "name": "_sip._tcp.shop.dk", "ttl": 3600, "data": {"priority": 10, "weight": 5, "port": 5060, "target": "sip.example.com"}},
	{"type": "CAA", "name": "shop.dk", "ttl": 3600, "data": {"flags": 0, "tag": "issue", "value": "letsencrypt.org"}},
]


def bodies(text, zone="shop.dk"):
	found, left = zonefile.parse(text, zone, cloudflare.TTLS, cloudflare.TYPES)
	return [cloudflare.record_body(entry, zone, True) for entry in found], left


class ZoneFileTests(unittest.TestCase):
	def test_an_export_reads_back_as_the_same_records(self):
		text = zonefile.export(RECORDS, "shop.dk")
		self.assertIn("$ORIGIN shop.dk.", text)
		self.assertIn("cf-proxied:true", text)
		made, left = bodies(text)
		self.assertEqual(left, [])
		self.assertEqual(len(made), len(RECORDS))
		for record in RECORDS:
			self.assertTrue(any(zonefile.same(body, record) for body in made), record)
		# Proxied kept; Auto written as 300, as Cloudflare answers it
		self.assertTrue(next(body for body in made if body["type"] == "A")["proxied"])
		self.assertEqual(next(body for body in made if body["type"] == "A")["ttl"], 300)

	def test_a_long_text_is_written_in_strings_dns_takes(self):
		line = next(item for item in zonefile.export(RECORDS, "shop.dk").splitlines() if "dkim" in item)
		self.assertIn('" "', line)
		self.assertTrue(all(len(part) <= 255 for part in line.split('"')[1::2]))

	def test_a_zone_file_as_other_hosts_write_it(self):
		text = """
$ORIGIN shop.dk.
$TTL 1h
@	IN	SOA	ns1.host.net. hostmaster.shop.dk. (
		2024010101 ; serial
		3600 900 604800 300 )
@		IN	NS	ns1.host.net.
		IN	A	203.0.113.10
www	600	IN	CNAME	@
mail		IN	MX	20 mx.example.com.
@		IN	TXT	"v=spf1 " "include:example.com -all" ; two strings
blog.other.dk.	IN	A	203.0.113.11
ftp		IN	HINFO	"x" "y"
_xmpp._tcp	IN	SRV	5 0 5269 xmpp.example.com.
"""
		made, left = bodies(text)
		kinds = [(body["type"], body["name"]) for body in made]
		self.assertEqual(kinds, [("A", "shop.dk"), ("CNAME", "www.shop.dk"), ("MX", "mail.shop.dk"), ("TXT", "shop.dk"), ("SRV", "_xmpp._tcp.shop.dk")])
		self.assertEqual(made[0]["ttl"], 3600)
		self.assertEqual(made[1]["content"], "shop.dk")
		self.assertEqual(made[1]["ttl"], 600)
		self.assertEqual(made[2]["priority"], 20)
		self.assertEqual(made[3]["content"], '"v=spf1 " "include:example.com -all"')
		# SOA and the zone's own NS are the host's, not said; another domain's and an unknown type are
		self.assertEqual([item["why"] for item in left], ["blog.other.dk is not in shop.dk", "HINFO records are not made here"])

	def test_a_record_there_already_is_known(self):
		have = {"type": "TXT", "name": "shop.dk", "content": '"v=spf1 include:example.com -all"'}
		made, _ = bodies('@ 3600 IN TXT "v=spf1 " "include:example.com -all"')
		self.assertTrue(zonefile.same(made[0], have))
		self.assertFalse(zonefile.same({"type": "MX", "name": "shop.dk", "content": "mx.example.com", "priority": 10},
			{"type": "MX", "name": "shop.dk", "content": "mx.example.com.", "priority": 20}))

	def test_ttls_as_the_host_takes_them(self):
		self.assertEqual(zonefile.ttl_seconds("1h30m"), 5400)
		self.assertIsNone(zonefile.ttl_seconds("IN"))
		self.assertEqual(zonefile.nearest_ttl(1, cloudflare.TTLS), 1)
		self.assertEqual(zonefile.nearest_ttl(400, cloudflare.TTLS), 600)
		self.assertEqual(zonefile.nearest_ttl(10 ** 7, cloudflare.TTLS), 86400)


if __name__ == "__main__":
	unittest.main()
