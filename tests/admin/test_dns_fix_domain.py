"""Import's Fix domain: a zone file of another domain (an export of one site pasted into another) made the open domain's,
every name of the old domain changed and nothing else (1.0.195)"""
import json
from pathlib import Path
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


def body(text, start):
	"""A function of app.js, from its start to the line that closes it"""
	at = text.index(start)
	return text[at:text.index("\n}\n", at) + 3]


EXPORT = """;; 304.dk, exported by Harbor 2026-12-04 18:59 UTC
$ORIGIN 304.dk.
$TTL 300

*.304.dk.  	300	IN	CNAME	304.dk. ; cf_tags=cf-proxied:true
304.dk.    	300	IN	CNAME	prod-01.example.com. ; cf_tags=cf-proxied:true
www.304.dk.	300	IN	CNAME	304.dk. ; cf_tags=cf-proxied:true
x304.dk.	300	IN	A	203.0.113.10
"""


class FixDomainTests(unittest.TestCase):
	def run_js(self, script):
		text = APP_JS.read_text()
		harness = body(text, "function zoneFileDomain(") + body(text, "function zoneFileRetarget(") + script
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return json.loads(result.stdout)

	def test_the_domain_is_found(self):
		found = self.run_js("""console.log(JSON.stringify([
	zoneFileDomain(%s),
	zoneFileDomain("example.org.\\t3600\\tIN\\tSOA\\tns1.example.org. admin.example.org. 1 2 3 4 5\\n"),
	zoneFileDomain(";; Domain:     Example.NET.\\n;; Exported: 2026\\nwww 300 IN A 203.0.113.10\\n"),
	zoneFileDomain("www 300 IN A 203.0.113.10"),
]));""" % json.dumps(EXPORT))
		self.assertEqual(found, ["304.dk", "example.org", "", ""])

	def test_every_name_of_it_is_changed_and_nothing_else(self):
		done = self.run_js("console.log(JSON.stringify(zoneFileRetarget(%s, '304.dk', 'example.com')));" % json.dumps(EXPORT))
		self.assertEqual(done["count"], 7)
		self.assertIn("$ORIGIN example.com.", done["text"])
		self.assertIn(";; example.com, exported by Harbor", done["text"])
		self.assertIn("*.example.com.  \t300\tIN\tCNAME\texample.com.", done["text"])
		self.assertIn("www.example.com.\t300\tIN\tCNAME\texample.com.", done["text"])
		# Another server's name and a longer name that only ends the same are left as they are
		self.assertIn("prod-01.example.com.", done["text"])
		self.assertIn("x304.dk.", done["text"])

	def test_it_is_shown_only_for_another_domain(self):
		text = APP_JS.read_text()
		dialog = body(text, "function importDnsZone(")
		self.assertIn('fix.hidden = !found || found === dnsOpenName().toLowerCase();', dialog)
		self.assertIn('area.addEventListener("input", fixable);', dialog)
		# In the field's heading, not a label: a click on its words would press it
		self.assertIn('el("div", { className: "dns-field" }, el("div", { className: "dns-field-head" }', dialog)


if __name__ == "__main__":
	unittest.main()
