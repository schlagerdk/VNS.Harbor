"""A mail domain's relay is said under its name in Mail's list, in its card's icon and colour: as a badge beside it, it
left schlager.dk cut to schlag… (1.0.227)"""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


def lifted(source, start, end):
	index = source.index(start)
	return source[index:source.index(end, index) + len(end)]


class MailDomainRowTests(unittest.TestCase):
	def test_relay_under_the_name(self):
		source = APP.read_text()
		code = lifted(source, "const MAIL_RELAYS = [", "]];\n") + lifted(source, "const mailRelayNote = (relay) => {", "\n};\n") \
			+ lifted(source, "function domainRowText(", "\n}\n")
		harness = r"""
const assert = require("node:assert/strict");
const el = (tag, props = {}, ...children) => ({ tag, ...props, children });
const svgIcon = (name) => ({ icon: name });
const dnsOwnerOf = (item) => item.own ? { tone: "own", text: "Own", title: "Our own" } : null;
""" + code + r"""
const row = domainRowText({ own: true }, "schlager.dk", mailRelayNote("nonlocal"));
assert.equal(row.children[0].textContent, "schlager.dk");
const counted = domainRowText({ own: true }, "vns.dk", [], { count: "2/20" });
assert.equal(counted.children[0].className, "dns-zone-top", "the count on the name's line");
assert.deepEqual(counted.children[0].children[1], { count: "2/20" });
const under = row.children[1];
assert.equal(under.className, "dns-zone-meta");
assert.equal(under.children[0].className, "dns-zone-owner own");
assert.equal(under.children[1].className, "dns-zone-relay tone-amber");
assert.deepEqual(under.children[1].children[0], { icon: "corner" });
assert.equal(under.children[1].children[1].textContent, "Relay Non-Local");
assert.deepEqual(mailRelayNote(""), [], "mailboxes here: nothing said");
// Without more to say, the line is as the DNS list has it
assert.equal(domainRowText({ own: true }, "vns.dk").children[1].className, "dns-zone-owner own");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertIn("domainRowText(item, item.name, mailRelayNote(item.relay),", source)
		self.assertNotIn("mail-relay-badge", source)

	def test_lined_up_down_the_list(self):
		"""The relay stood after whose it is, where that name ended: down a long list it moved from row to row. Now at
		the line's right, and the count on the name's line, so neither moves it (1.0.228)"""
		css = (ROOT_DIR / "admin/static/style.css").read_text()
		self.assertIn("flex: none; align-items: center; gap: 5px; margin-left: auto;", css)
		self.assertIn(".dns-zone .dns-zone-top { display: flex;", css)
		self.assertIn(".dns-zone-relay.tone-teal { color: #39c5cf; }", css)
		source = APP.read_text()
		self.assertIn('mailRelayNote(item.relay),\n\t\t\titem.relay === "all" ? null : el("small", { className: "mail-domain-count"', source)


if __name__ == "__main__":
	unittest.main()
