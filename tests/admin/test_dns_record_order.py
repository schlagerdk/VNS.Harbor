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

	def test_internal_addresses_are_apart_from_external(self):
		source = APP.read_text()
		lifted = ""
		for name in ("privateIPv4", "dnsScope", "dnsScopes"):
			start = source.index(f"function {name}(")
			lifted += source[start:source.index("\n}\n", start) + 3]
		harness = lifted + r"""
const assert = require("node:assert/strict");
const a = (content) => ({ type: "A", content });
for (const address of ["10.0.0.5", "192.168.1.10", "172.16.0.1", "172.31.255.1", "100.64.0.1", "169.254.1.1"]) assert.equal(dnsScope(a(address)), "internal", address);
for (const address of ["203.0.113.5", "172.32.0.1", "192.169.0.1", "100.128.0.1"]) assert.equal(dnsScope(a(address)), "external", address);
const six = (content) => dnsScope({ type: "AAAA", content });
assert.deepEqual([six("fd00::1"), six("FE80::1"), six("::1"), six("2001:db8::1")], ["internal", "internal", "internal", "external"]);
assert.equal(dnsScope({ type: "TXT", content: "10.0.0.5" }), "");
const [one, two, three] = [a("192.168.1.10"), a("203.0.113.5"), a("10.0.0.5")];
assert.deepEqual(dnsScopes([one, two, three]), [["external", [two]], ["internal", [one, three]]]);
assert.deepEqual(dnsScopes([one]), [["internal", [one]]]);
assert.deepEqual(dnsScopes([two]), [["", [two]]]);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_aliases_are_gathered_by_where_they_end(self):
		source = APP.read_text()
		lifted = ""
		for name in ("dnsAliasEnd", "dnsAliasParts"):
			start = source.index(f"function {name}(")
			lifted += source[start:source.index("\n}\n", start) + 3]
		harness = lifted + r"""
const assert = require("node:assert/strict");
const c = (name, content) => ({ type: "CNAME", name, content });
const all = [c("shop.dk", "home.shop.dk"), c("calendar.shop.dk", "ghs.example.com"), c("docs.shop.dk", "ghs.example.com"), c("cdn.shop.dk", "Web.shop.dk."),
	c("www.shop.dk", "shop.dk"), c("*.shop.dk", "web.shop.dk"), c("*.lab.shop.dk", "lab.shop.dk"), { type: "A", name: "home.shop.dk", content: "203.0.113.5" }];
const aliases = all.filter((record) => record.type === "CNAME");
const seen = (parts) => parts.map(([scope, found, head]) => [scope, head?.[1], head?.[2], found.map((record) => record.name).join(" ")]);
assert.deepEqual(seen(dnsAliasParts(aliases, all, "shop.dk")), [
	["alias", "home.shop.dk", "203.0.113.5", "shop.dk www.shop.dk"], ["alias", "web.shop.dk", "", "cdn.shop.dk *.shop.dk"],
	["elsewhere", "ghs.example.com", "Outside shop.dk", "calendar.shop.dk docs.shop.dk"], ["alone", "Others", "The only alias to where it leads", "*.lab.shop.dk"]]);
// A few, or all to one place: a plain list
assert.deepEqual(dnsAliasParts(aliases.slice(0, 5), all, "shop.dk"), [["", aliases.slice(0, 5)]]);
const same = ["a", "b", "c", "d", "e", "f"].map((name) => c(name + ".shop.dk", "web.shop.dk"));
assert.deepEqual(dnsAliasParts(same, same, "shop.dk"), [["", same]]);
// Aliases that go in a ring: no endless loop
const ring = [c("a.shop.dk", "b.shop.dk"), c("b.shop.dk", "a.shop.dk")];
assert.equal(dnsAliasEnd(ring[0], ring), "a.shop.dk");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
