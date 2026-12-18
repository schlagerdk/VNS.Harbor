"""A domain in Cloudflare whose name servers point elsewhere at its registry (moved back to Simply.com, say) is said to
be not in use, before Cloudflare marks it moved: what is changed in it makes no difference, and Harbor offers Remove…
or a move back. Its mail DNS goes where its DNS is kept (1.0.293)"""
import ast
import importlib.util
from pathlib import Path
import subprocess
import types
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"

spec = importlib.util.spec_from_file_location("cloudflare_for_away", ROOT_DIR / "lib/cloudflare.py")
cloudflare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cloudflare)

SIMPLY = ("ns1.simply.com", "ns2.simply.com", "ns3.simply.com", "ns4.simply.com")
OURS = ["sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"]


def dig(answers):
	"""dig as the registry answers it: +short NS of the parent, then the delegation in its authority section"""
	asked = []

	def run(command, **kwargs):
		asked.append(command)
		if "+short" in command:
			out = answers.get(command[-1], "")
		else:
			out = answers.get((command[-3], command[-1]), "")
		return types.SimpleNamespace(stdout=out, returncode=0)
	run.asked = asked
	return run


class DelegationTests(unittest.TestCase):
	def test_the_registry_is_asked_not_a_resolver(self):
		run = dig({"dk": "b.nic.dk.\nc.nic.dk.\n", ("@b.nic.dk", "clinique-m.dk"): ";; comment\n" + "".join(
			f"clinique-m.dk.\t\t86400\tIN\tNS\t{server}.\n" for server in reversed(SIMPLY))})
		self.assertEqual(cloudflare.delegation("Clinique-M.dk", run=run), list(SIMPLY))
		self.assertIn("+norecurse", run.asked[-1])

	def test_the_nearest_parent_with_servers_and_none_when_unknown(self):
		run = dig({"co.uk": "dns1.nic.uk.\n", ("@dns1.nic.uk", "shop.co.uk"): "shop.co.uk. 3600 IN NS woz.ns.cloudflare.com.\nshop.co.uk. 3600 IN NS sofia.ns.cloudflare.com.\n"})
		self.assertEqual(cloudflare.delegation("shop.co.uk", run=run), sorted(OURS))
		self.assertIsNone(cloudflare.delegation("shop.dk", run=dig({"dk": "b.nic.dk.\n"})))

		def missing(command, **kwargs):
			raise OSError("no dig")
		self.assertIsNone(cloudflare.delegation("shop.dk", run=missing))

	def test_the_list_asks_the_registry_s_servers_once_for_many_domains(self):
		answer = lambda name: f"{name}. 86400 IN NS ns1.simply.com.\n"
		run = dig({"dk": "b.nic.dk.\n", ("@b.nic.dk", "a.dk"): answer("a.dk"), ("@b.nic.dk", "b.dk"): answer("b.dk")})
		parents = {}
		self.assertEqual(cloudflare.delegation("a.dk", run=run, parents=parents), ["ns1.simply.com"])
		self.assertEqual(cloudflare.delegation("b.dk", run=run, parents=parents), ["ns1.simply.com"])
		self.assertEqual(sum("+short" in command for command in run.asked), 1)
		# DNS's list asks them all when it is read, not only the domain opened
		source = APP.read_text()
		self.assertIn("reading.then((found) => readDnsDelegations(found.zones || []))", source)
		self.assertIn('@app.route("/api/dns/zones/delegations")', (ROOT_DIR / "admin/app.py").read_text())

	def test_only_its_own_pair_of_cloudflare_s_serves_the_zone(self):
		zone = {"name": "shop.dk", "name_servers": OURS}
		self.assertTrue(cloudflare.serves(zone, sorted(OURS)))
		self.assertFalse(cloudflare.serves(zone, list(SIMPLY)))
		self.assertFalse(cloudflare.serves(zone, ["ada.ns.cloudflare.com", "bob.ns.cloudflare.com"]))
		self.assertIsNone(cloudflare.serves(zone, None))


class MailZoneTests(unittest.TestCase):
	def test_mail_dns_goes_to_simply_while_it_keeps_the_dns_of_an_active_zone(self):
		source = (ROOT_DIR / "admin/app.py").read_text()
		node = next(item for item in ast.parse(source).body if isinstance(item, ast.FunctionDef) and item.name == "mail_zone")
		products = [{"name": "shop.dk", "object": "p1", "name_servers": list(SIMPLY)}]
		zone = {"id": "z1", "name": "shop.dk", "status": "active"}
		simply_module = types.SimpleNamespace(load=lambda: {"key": "k"}, SimplyError=Exception, keeps_dns=lambda servers: all(item.endswith(".simply.com") for item in servers))
		self.registry = None
		namespace = {"_cloudflare": types.SimpleNamespace(load=lambda: {"token": "t"}, CloudflareError=Exception, serves=cloudflare.serves,
			delegation=lambda name: self.registry), "_simply": simply_module,
			"_mailcow": types.SimpleNamespace(ascii_host=lambda name: name.lower()), "cloudflare_zones": lambda settings: [zone],
			"simply_products": lambda simply: products}
		exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
		settings, found = namespace["mail_zone"]("shop.dk")
		self.assertTrue(found.get("simply"))
		# The registry asked, not answering: Simply.com's list tells
		self.assertTrue(namespace["mail_zone"]("shop.dk")[1].get("simply"))
		# Simply.com's list behind the registry, which has Cloudflare's: the records are in Cloudflare (said missing in
		# Simply.com's empty zone)
		self.registry = sorted(OURS)
		self.assertEqual(namespace["mail_zone"]("shop.dk")[1], zone)
		self.registry = list(SIMPLY)
		self.assertTrue(namespace["mail_zone"]("shop.dk")[1].get("simply"))
		products[0]["name_servers"] = OURS
		self.assertEqual(namespace["mail_zone"]("shop.dk")[1], zone)


class AwayInTheListTests(unittest.TestCase):
	def test_a_zone_is_away_when_moved_or_delegated_elsewhere(self):
		source = APP.read_text()
		start = source.index("const cloudflareServer =")
		helpers = source[start:source.index("// Every domain, Cloudflare's and Simply.com's, as one list", start)]
		away = source.index("const dnsAwayServers =")
		helpers += source[away:source.index("function dnsAwayPanel(", away)]
		self.assertIn("dnsAwayPanel(zone)", source)
		harness = "let simplyDomains = [];\nconst simplyOf = (name) => simplyDomains.find((item) => item.ascii === name);\n" + helpers + r"""
const assert = require("node:assert/strict");
assert.equal(dnsZoneMark({ name: "a.dk", status: "active" }), "");
assert.equal(dnsZoneMark({ name: "a.dk", status: "pending" }), "pending");
assert.equal(dnsZoneMark({ name: "a.dk", status: "moved" }), "moved");
// Its registry asked when opened: elsewhere is not in use, its own pair is fine
assert.equal(dnsZoneMark({ name: "a.dk", status: "active", delegation: { name_servers: ["ns1.simply.com"], cloudflare: false } }), "not in use");
assert.equal(dnsZoneMark({ name: "a.dk", status: "active", delegation: { name_servers: ["woz.ns.cloudflare.com"], cloudflare: true } }), "");
// Not answered yet: never guessed from Simply.com's list, which flashed not in use until the registry answered
simplyDomains = [{ ascii: "b.dk", name_servers: ["ns1.simply.com", "ns2.simply.com"] }, { ascii: "c.dk", name_servers: ["woz.ns.cloudflare.com"] }];
assert.equal(dnsZoneAway({ name: "b.dk", status: "active" }), false);
assert.equal(dnsZoneMark({ name: "b.dk", status: "active" }), "");
// The registry answered without knowing: Simply.com's list tells for one registered there
const unknown = { name_servers: null, cloudflare: null };
assert.equal(dnsZoneAway({ name: "b.dk", status: "active", delegation: unknown }), true);
assert.equal(dnsZoneAway({ name: "c.dk", status: "active", delegation: unknown }), false);
assert.equal(dnsZoneAway({ name: "b.dk", status: "pending" }), false);
// The panel's name servers: the registry's, else those Cloudflare saw when it marked it moved, else Simply.com's list
assert.deepEqual(dnsAwayServers({ name: "b.dk", status: "moved", observed_name_servers: ["ns3.simply.com"], delegation: { name_servers: ["ns9.example.com"] } }), ["ns9.example.com"]);
assert.deepEqual(dnsAwayServers({ name: "b.dk", status: "moved", observed_name_servers: ["ns3.simply.com"], delegation: unknown }), ["ns3.simply.com"]);
assert.deepEqual(dnsAwayServers({ name: "b.dk", status: "moved", observed_name_servers: [] }), ["ns1.simply.com", "ns2.simply.com"]);
assert.deepEqual(dnsAwayServers({ name: "x.dk", status: "moved" }), []);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
