"""Who may reach a site (Blocking on its card): what Apache is told about a visitor (lib/gate.py), whose address is
believed (Cloudflare's word only from Cloudflare, a proxy's only from this server), and the lines in the site's
Apache config (harbor/sites/gate.py)"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "lib"))
sys.path.insert(0, str(ROOT_DIR))
import gate  # noqa: E402
from harbor.sites import gate as site_gate  # noqa: E402

PLACES = {"77.88.8.8": ("RU", "EU"), "203.0.113.5": ("CN", "AS"), "185.150.199.37": ("DK", "EU")}
CLOUDFLARE = "172.70.1.1"


class DecideTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.folder = Path(folder.name)
		gate.CACHE.clear()

	def rules(self, **rules):
		(self.folder / "shop.example.com.json").write_text(json.dumps({"countries": [], "continents": [], "allow": [], "block": [], **rules}))
		gate.CACHE.clear()

	def decide(self, remote, cloudflare="", forwarded="", site="shop.example.com"):
		return gate.decide(site, remote, cloudflare, forwarded, folder=self.folder, where=lambda address: PLACES.get(address, ("", "")))

	def test_a_country_or_region_kept_out_and_an_address_blocked(self):
		self.rules(countries=["RU"], continents=["AS"], block=[{"address": "198.51.100.0/24", "reason": "Scans"}])
		self.assertEqual(self.decide("77.88.8.8"), "deny")
		self.assertEqual(self.decide("203.0.113.5"), "deny", "in Asia")
		self.assertEqual(self.decide("198.51.100.9"), "deny")
		self.assertEqual(self.decide("185.150.199.37"), "ok")
		self.assertEqual(self.decide("10.0.0.1"), "ok", "a country not known is let in")

	def test_a_country_taken_off_again_in_a_region_kept_out(self):
		self.rules(continents=["EU"], exempt=["DK"])
		self.assertEqual(self.decide("185.150.199.37"), "ok", "Denmark let in")
		self.assertEqual(self.decide("77.88.8.8"), "deny", "the rest of Europe kept out")

	def test_what_a_visitor_kept_out_gets(self):
		self.rules(countries=["RU"], response="notfound")
		self.assertEqual(self.decide("77.88.8.8"), "notfound")
		self.rules(countries=["RU"], response="redirect", target="https://www.example.org/away")
		self.assertEqual(self.decide("77.88.8.8"), "go https://www.example.org/away")
		self.assertEqual(self.decide("185.150.199.37"), "ok")
		self.rules(countries=["RU"], response="redirect", target="javascript:alert(1)")
		self.assertEqual(self.decide("77.88.8.8"), "deny", "no address to send them to: 403")

	def test_these_addresses_only(self):
		self.rules(mode="only", only=["185.150.199.0/24"], countries=["DK"])
		self.assertEqual(self.decide("185.150.199.37"), "ok", "among them, whatever its country")
		self.assertEqual(self.decide("10.0.0.1"), "deny")
		self.rules(mode="everywhere", only=["185.150.199.0/24"])
		self.assertEqual(self.decide("10.0.0.1"), "ok", "the list kept, but not used")

	def test_always_allowed_wins(self):
		self.rules(countries=["RU"], block=[{"address": "77.88.8.0/24"}], allow=["77.88.8.8"])
		self.assertEqual(self.decide("77.88.8.8"), "ok")
		self.assertEqual(self.decide("77.88.8.9"), "deny")

	def test_cloudflare_is_believed_only_from_cloudflare(self):
		self.rules(countries=["RU"])
		self.assertEqual(self.decide(CLOUDFLARE, cloudflare="77.88.8.8"), "deny", "the visitor behind Cloudflare's proxy")
		self.assertEqual(self.decide("185.150.199.37", cloudflare="203.0.113.99"), "ok")
		self.assertEqual(self.decide("77.88.8.8", cloudflare="185.150.199.37"), "deny", "anyone else cannot claim another address")

	def test_x_forwarded_for_is_believed_only_from_this_server(self):
		self.rules(countries=["RU"])
		self.assertEqual(self.decide("127.0.0.1", forwarded="10.1.1.1, 77.88.8.8"), "deny", "its last address, the one the proxy saw")
		self.assertEqual(self.decide("77.88.8.8", forwarded="185.150.199.37"), "deny")

	def test_no_rules_or_nonsense_lets_in(self):
		self.assertEqual(self.decide("77.88.8.8"), "ok")
		self.rules(countries=["RU"])
		self.assertEqual(self.decide("not an address"), "ok")
		self.assertEqual(self.decide("77.88.8.8", site="../shop.example.com"), "ok")

	def test_new_rules_read_at_once(self):
		self.rules(countries=["RU"])
		self.assertEqual(self.decide("77.88.8.8"), "deny")
		self.rules()
		self.assertEqual(self.decide("77.88.8.8"), "ok")


CONFIG = """<VirtualHost *:80>
  ServerName shop.example.com
  Redirect permanent / https://shop.example.com/
</VirtualHost>

<VirtualHost *:443>
  ServerName shop.example.com
  DocumentRoot /var/www/shop.example.com
</VirtualHost>
"""


class ConfigTests(unittest.TestCase):
	def test_the_lines_in_each_host_once_and_taken_away_whole(self):
		text = site_gate.with_gate(CONFIG, "shop.example.com")
		self.assertEqual(text.count(site_gate.START), 2)
		self.assertEqual(text.count("  Use HarborGate shop.example.com\n"), 2, "the server-wide macro, with the site's name")
		self.assertEqual(site_gate.with_gate(text, "shop.example.com"), text, "once")
		self.assertTrue(site_gate.gated(text))
		self.assertFalse(site_gate.gated(text.replace("Use HarborGate", "RewriteEngine On")), "older lines are put in again")
		self.assertEqual(site_gate.without_gate(text), CONFIG)
		page = site_gate.with_gate(CONFIG, "shop.example.com", page=True)
		self.assertEqual(page.count("ErrorDocument 403 /vns-offline/no-access.html"), 2, "the No access page for those kept out")
		self.assertEqual(site_gate.without_gate(page), CONFIG)

	def test_the_macro_asks_harbor_and_answers_as_it_says(self):
		macro = (ROOT_DIR / "templates/apache/vns-gate.conf").read_text()
		self.assertIn("<Macro HarborGate $site>", macro)
		self.assertIn('"${harborgate:$site;%{REMOTE_ADDR};%{HTTP:CF-Connecting-IP};%{HTTP:X-Forwarded-For}}" "^(\\S*)(?: (.+))?$"', macro)
		self.assertIn("RewriteRule ^ %{ENV:HARBOR_GATE_TO} [R=302,NE,L,UnsafeAllow3F]", macro)
		self.assertIn(r"!^/\.well-known/acme-challenge/", macro, "Let's Encrypt is never kept out")
		self.assertIn("RewriteRule ^ %1 [R=307,NE,L,UnsafeAllow3F,CO=harbor_gate_retry:1:%{SERVER_NAME}:1:/:0:1]", macro,
		              "no answer (a process from before a reload): asked again on a new connection")
		self.assertEqual(macro.count("R=307"), 2, "twice only, then let in")
		self.assertEqual(macro.count("$site"), 2, "the site's name only where Harbor is asked (and in its heading)")

if __name__ == "__main__":
	unittest.main()
