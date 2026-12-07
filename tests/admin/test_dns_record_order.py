"""A type's records are in order: the domain itself (@) first, its names A to Z, a wildcard last, and under one name
an MX by priority (they came as Cloudflare sent them, the MX records' priorities mixed) (1.0.222)"""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class DnsRecordOrderTests(unittest.TestCase):
	def test_records_are_in_order(self):
		source = APP.read_text()
		start = source.index("function dnsRecordOrder(")
		helper = source[start:source.index("\n}\n", start) + 3]
		self.assertIn(".sort(dnsRecordOrder(dnsOpenName()))", source)
		harness = helper + r"""
const assert = require("node:assert/strict");
const order = (records) => records.sort(dnsRecordOrder("shop.dk")).map((record) => [record.name, record.priority ?? record.content].join(" "));
assert.deepEqual(order([{ name: "*.shop.dk", content: "shop.dk" }, { name: "calendar.shop.dk", content: "g" }, { name: "shop.dk", content: "p" },
	{ name: "www.shop.dk", content: "shop.dk" }, { name: "docs.shop.dk", content: "g" }]),
	["shop.dk p", "calendar.shop.dk g", "docs.shop.dk g", "www.shop.dk shop.dk", "*.shop.dk shop.dk"]);
assert.deepEqual(order([{ name: "shop.dk", priority: 30, content: "aspmx3" }, { name: "shop.dk", priority: 20, content: "alt2" },
	{ name: "shop.dk", priority: 10, content: "aspmx" }, { name: "shop.dk", priority: 20, content: "alt1" }, { name: "shop.dk", priority: 30, content: "aspmx2" }]), ["shop.dk 10", "shop.dk 20", "shop.dk 20", "shop.dk 30", "shop.dk 30"]);
const mx = [{ name: "shop.dk", priority: 20, content: "alt2" }, { name: "shop.dk", priority: 20, content: "alt1" }].sort(dnsRecordOrder("shop.dk"));
assert.deepEqual(mx.map((record) => record.content), ["alt1", "alt2"]);
assert.deepEqual(order([{ name: "vns._domainkey.shop.dk", content: "k" }, { name: "shop.dk", content: "spf" }, { name: "_dmarc.shop.dk", content: "d" }]),
	["shop.dk spf", "_dmarc.shop.dk d", "vns._domainkey.shop.dk k"]);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
