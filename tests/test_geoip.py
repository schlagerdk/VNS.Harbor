"""The country of an address from a MaxMind DB file (DB-IP Lite's format), read without a library: a small file made
here, as the format describes it, with a network in Denmark and one in Russia"""
import gzip
import io
import ipaddress
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import geoip  # noqa: E402


def encode(value):
	"""A value in the format's data section (maps, strings and unsigned numbers are all the reader here needs)"""
	def control(kind, size):
		head = b""
		if size >= 29:
			head, size = bytes([size - 29]), 29
		if kind <= 7:
			return bytes([(kind << 5) | size]) + head
		return bytes([size, kind - 7]) + head
	if isinstance(value, dict):
		return control(7, len(value)) + b"".join(encode(key) + encode(item) for key, item in value.items())
	if isinstance(value, str):
		data = value.encode()
		return control(2, len(data)) + data
	if isinstance(value, int):
		data = value.to_bytes(4, "big").lstrip(b"\0")
		return control(6, len(data)) + data
	raise TypeError(value)


def database(networks, ip_version=6):
	"""A MaxMind DB file with 24-bit records: networks {"185.150.199.0/24": record}"""
	data = b""
	offsets = []
	for record in networks.values():
		offsets.append(len(data))
		data += encode(record)
	# A binary tree of the networks' bits, IPv4 under 96 zero bits in an IPv6 tree
	nodes = [[None, None]]
	for network, offset in zip(networks, offsets):
		net = ipaddress.ip_network(network)
		# Its bits from the top: an IPv4 network under 96 zero bits in an IPv6 tree
		bits = format(int(net.network_address), f"0{net.max_prefixlen}b")[:net.prefixlen]
		if ip_version == 6 and net.version == 4:
			bits = "0" * 96 + bits
		node = 0
		for index, bit in enumerate(int(char) for char in bits):
			if index == len(bits) - 1:
				nodes[node][bit] = ("data", offset)
				break
			if not isinstance(nodes[node][bit], int):
				nodes.append([None, None])
				nodes[node][bit] = len(nodes) - 1
			node = nodes[node][bit]
	count = len(nodes)
	tree = b""
	for left, right in nodes:
		for item in (left, right):
			value = count if item is None else item if isinstance(item, int) else count + 16 + item[1]
			tree += value.to_bytes(3, "big")
	meta = encode({"node_count": count, "record_size": 24, "ip_version": ip_version, "build_epoch": 1796000000,
				   "database_type": "DBIP-Country-Lite", "binary_format_major_version": 2})
	return tree + b"\0" * 16 + data + geoip.METADATA_MARKER + meta


DENMARK = {"country": {"iso_code": "DK"}, "continent": {"code": "EU"}}
RUSSIA = {"country": {"iso_code": "RU"}, "continent": {"code": "EU"}}


class ReaderTests(unittest.TestCase):
	def test_an_address_in_a_network_and_one_in_none(self):
		reader = geoip.Reader(database({"185.150.199.0/24": DENMARK, "77.88.0.0/18": RUSSIA}))
		self.assertEqual(reader.lookup("185.150.199.37")["country"]["iso_code"], "DK")
		self.assertEqual(reader.lookup("77.88.8.8")["country"]["iso_code"], "RU")
		self.assertEqual(reader.lookup("::ffff:77.88.8.8")["country"]["iso_code"], "RU", "an IPv4 address written as IPv6")
		self.assertIsNone(reader.lookup("10.0.0.1"))
		self.assertEqual(reader.build_epoch, 1796000000)

	def test_not_a_database(self):
		with self.assertRaises(ValueError):
			geoip.Reader(b"not one")

	def test_where_reads_the_file_on_this_server(self):
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "dbip-country-lite.mmdb"
			path.write_bytes(database({"185.150.199.0/24": DENMARK}))
			saved = geoip.DATABASE
			geoip.DATABASE = path
			geoip.where.cache_clear()
			try:
				self.assertEqual(geoip.reader.__defaults__, (saved,))
				geoip.reader.__defaults__ = (path,)
				self.assertEqual(geoip.where("185.150.199.37"), ("DK", "EU"))
				self.assertEqual(geoip.where("192.0.2.1"), ("", ""))
				self.assertTrue(geoip.state(path)["ready"])
			finally:
				geoip.reader.__defaults__ = (saved,)
				geoip.DATABASE = saved
				geoip.where.cache_clear()

	def test_fetched_this_month_or_last_and_checked_first(self):
		packed = gzip.compress(database({"185.150.199.0/24": DENMARK}))
		asked = []

		def opener(request, timeout=0):
			asked.append(request.full_url)
			if "2026-12" in request.full_url:
				raise OSError("not out yet")
			return io.BytesIO(packed)
		import datetime
		with tempfile.TemporaryDirectory() as folder:
			self.assertEqual(geoip.update(folder, datetime.date(2026, 12, 1), opener), "2026-11")
			self.assertTrue((Path(folder) / "dbip-country-lite.mmdb").is_file())
		self.assertEqual(len(asked), 2)

	def test_every_country_once_with_its_continent(self):
		found = geoip.countries()
		self.assertEqual(len({item["code"] for item in found}), len(found))
		self.assertTrue(all(item["continent"] in geoip.CONTINENTS for item in found))
		self.assertIn({"code": "DK", "name": "Denmark", "continent": "EU"}, found)


if __name__ == "__main__":
	unittest.main()
