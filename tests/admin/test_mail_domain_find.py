"""Mail's list of domains is found by what a domain's badge says too: relay all, non-local (1.0.222)"""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


def lifted(source, start):
	at = source.index(start)
	return source[at:source.index("\n}\n", at) + 3] if source[at:].startswith("function") else source[at:source.index("\n", at) + 1]


class MailDomainFindTests(unittest.TestCase):
	def test_found_by_its_badge(self):
		source = APP.read_text()
		at = source.index("const MAIL_RELAYS = [")
		relays = source[at:source.index("]];", at) + 4]
		parts = [lifted(source, name) for name in ("function searchWords(", "function matchesWords(", "function mailDomainMatches(", "const mailRelayName = ")]
		self.assertIn("mailDomains.filter((item) => mailDomainMatches(item, words))", source)
		harness = relays + "".join(parts) + r"""
const assert = require("node:assert/strict");
const unicodeNames = (name) => name, dnsOwnerWords = () => "";
const domains = [{ domain: "2dm.dk", relay: "nonlocal" }, { domain: "anden.dk", relay: "all" }, { domain: "shop.dk", relay: "" }, { domain: "b.dk", relay: "relay" }];
const find = (typed) => domains.filter((item) => mailDomainMatches(item, searchWords(typed))).map((item) => item.domain);
assert.deepEqual(find("Relay All"), ["anden.dk"]);
assert.deepEqual(find("non-local"), ["2dm.dk"]);
assert.deepEqual(find("relay"), ["2dm.dk", "anden.dk", "b.dk"]);
assert.deepEqual(find("!relay"), ["shop.dk"]);
assert.deepEqual(find("shop"), ["shop.dk"]);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
