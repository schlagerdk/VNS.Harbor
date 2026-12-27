"""Whose a Cloudflare domain is: the users it is given to, else what an administrator noted (our own, or a customer's by
name until it is given to a user)"""
import ast
from pathlib import Path
import sys
import threading
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin/app.py"


class DnsOwnerTests(unittest.TestCase):
	def setUp(self):
		self.cfg = {"user": "martin", "name": "Martin", "users": [
			{"id": "u1", "name": "Jens", "role": "user", "dns": True, "dns_domains": ["jens.dk"]},
			{"id": "u2", "name": "Lise", "role": "user", "mail": True, "mail_domains": {"xn--tmrer-vua.dk": {}}}],
			# What Cloudflare noted on its own before 1.0.166: moved into the one register
			"dns_owners": {"Shop.dk": {"kind": "own"}}}
		self.saved = []
		self.app = Flask(__name__)
		zones = [{"id": "z1", "name": "shop.dk"}, {"id": "z2", "name": "jens.dk"}, {"id": "z3", "name": "tømrer.dk"}]
		names = ("api_dns_zones", "api_domain_owner", "given_to", "domain_key", "domain_owners", "domain_given_to", "domain_owner")
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in names]
		self.ns = {"app": self.app, "cfg": self.cfg, "CONFIG_LOCK": threading.RLock(), "save_config": lambda: self.saved.append(True), "audit": lambda text: None,
				   "error": lambda text, code=400: (jsonify(error=text), code), "require_admin": lambda: None, "dns_account": lambda: {},
				   "cloudflare_zones": lambda settings, fresh=False: zones,
				   "me": lambda: {"id": access.ROOT, "role": "admin"}, "access": access, "request": request, "jsonify": jsonify,
				   "_cloudflare": type("C", (), {"CloudflareError": Exception})}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "dns owner", "exec"), self.ns)

	def zones(self):
		with self.app.test_request_context():
			return {item["name"]: (item["given_to"], item["owner"]) for item in self.ns["api_dns_zones"]().get_json()["zones"]}

	def note(self, name, **body):
		with self.app.test_request_context(json=body):
			answer = self.ns["api_domain_owner"](name)
		return answer if isinstance(answer, tuple) else (answer, 200)

	def test_a_user_it_is_given_to_else_what_is_noted(self):
		self.assertEqual(self.zones(), {"shop.dk": ([], {"kind": "own"}), "jens.dk": (["Jens"], None), "tømrer.dk": (["Lise"], None)},
						 "Cloudflare's own note moved in; tømrer.dk given to Lise by its mail, as mailcow names it")
		self.assertNotIn("dns_owners", self.cfg)
		self.assertEqual(self.note("shop.dk", kind="customer", customer="  Ballerup   Super Arena ")[1], 200)
		self.assertEqual(self.zones()["shop.dk"], ([], {"kind": "customer", "customer": "Ballerup Super Arena"}))
		self.note("SHOP.dk", kind="")
		self.assertEqual(self.zones()["shop.dk"], ([], None))

	def test_one_given_to_a_user_is_theirs(self):
		"""Whose it is follows the users it is given to, by its DNS or its mail: not noted over them"""
		for name, user in (("jens.dk", "Jens"), ("tømrer.dk", "Lise"), ("xn--tmrer-vua.dk", "Lise")):
			with self.subTest(name=name):
				answer, code = self.note(name, kind="own")
				self.assertEqual(code, 400)
				self.assertIn(f"is given to {user}", answer.get_json()["error"])

	def test_a_customer_needs_a_name(self):
		self.zones()
		saved = len(self.saved)
		for body in ({"kind": "customer", "customer": " "}, {"kind": "someone"}, {"kind": "customer", "customer": "x" * 81}):
			with self.subTest(body=body):
				self.assertEqual(self.note("shop.dk", **body)[1], 400)
		self.assertEqual(self.note("not a domain", kind="own")[1], 400)
		self.assertEqual(len(self.saved), saved)


@unittest.skipUnless(__import__("shutil").which("node"), "Needs node")
class SiteDomainOwnerTests(unittest.TestCase):
	def test_a_site_has_its_domains_owner(self):
		"""A site whose binding is in a domain noted in Cloudflare or Mail shows whose it is, the nearest domain up"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		code = source[source.index("function siteDomainOwner("):source.index("// Whose a site is, beside its name")]
		harness = """
const dnsAscii = (name) => new URL("http://" + name).hostname;
let domainOwners = { "example.com": { owner: { kind: "own" } }, "xn--tmrer-vua.dk": { given_to: ["Lise"] } };
const check = (site, wanted) => { const got = JSON.stringify(siteDomainOwner(site)); if (got !== JSON.stringify(wanted)) throw new Error(got); };
check({ name: "shop.example.com", environments: [] }, { owner: { kind: "own" } });
check({ name: "folder", environments: [{ binding: "www.tømrer.dk" }] }, { given_to: ["Lise"] });
check({ name: "other.dk", environments: [{ binding: "*.other.dk", aliases: ["x.other.dk"] }] }, null);
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_the_search_finds_a_site_by_whose_it_is(self):
		"""Typing test at the top found nothing, though linux-01.vns.dk's card said test; user, customer and not find
		sites by their owner's kind, as in Mail and DNS"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		code = "".join(source[source.index(start):source.index(end)] for start, end in (
			("function dnsOwnerOf(", "// Its name, and whose it is on a line under it"), ("function siteDomainOwner(", "// Whose a site is, beside its name"),
			("function siteOwnerText(", "function matchesQuery(")))
		harness = """
const dnsAscii = (name) => new URL("http://" + name).hostname;
const currentUser = { admin: true };
let domainOwners = { "example.com": { owner: { kind: "customer", customer: "Arena" } } };
const check = (site, wanted) => { const got = siteOwnerText(site); if (got !== wanted) throw new Error(got); };
check({ name: "a.dk", given_to: ["test"], environments: [] }, "test user");
check({ name: "shop.example.com", environments: [] }, "arena customer");
check({ name: "other.dk", environments: [] }, "not set");
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


	def test_export_site_shows_and_finds_whose_a_site_is(self):
		"""Settings, Export Site: the chip of the site's card in its head, and the filter finds it by what the chip says"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		panel = source[source.index("async function openExportSettings("):source.index("async function openChangesSettings(")]
		head = panel[panel.index("const owned = "):panel.index("return node;")]
		self.assertIn("...[siteOwnerChip(owned)].filter(Boolean),", head[:head.index("node.dataset.search")])
		code = "".join(source[source.index(start):source.index(end)] for start, end in (
			("function dnsOwnerOf(", "// Its name, and whose it is on a line under it"), ("function siteDomainOwner(", "// Whose a site is, beside its name"),
			("function siteOwnerText(", "// What a site's badges say"), ("function listedSite(", "// Locked beside a site's name: the")))
		harness = """
const dnsAscii = (name) => new URL("http://" + name).hostname;
const currentUser = { admin: true }, kindLabel = { umbraco: "Umbraco" }, made = [];
const domainOwners = { "example.com": { owner: { kind: "customer", customer: "Arena" } }, "example.org": { owner: { kind: "own" } } };
const allSites = [{ name: "a.dk", harbor_server: "member", given_to: ["Jens"], environments: [] }, { name: "folder", environments: [{ binding: "www.example.com" }] }];
const search = (name, server) => {
	const site = { site: name, kind: "umbraco", environments: [] }, node = { dataset: {}, querySelector: () => null };
	OWNED
	SEARCH
	return node.dataset.search;
};
for (const [name, server, wanted] of [["a.dk", "member", "jens user"], ["folder", "", "arena customer"], ["shop.example.org", "member", "own own"], ["b.dk", "", "not set"]]) {
	if (search(name, server) !== `${name} umbraco ${wanted}`) throw new Error(search(name, server));
}
""".replace("OWNED", head[:head.index("const node =")]).replace("SEARCH", head[head.index("node.dataset.search"):])
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_every_settings_list_of_sites_shows_and_finds_whose_a_site_is(self):
		"""Convert DB, Changes and Umbraco access have the chip in each site's head and its words in the filter, as Export Site"""
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		for start, site in (("openConvertSettings", "ownedSite(site, server)"), ("openChangesSettings", "ownedSite(item.site, server)"), ("openUmbracoSettings", "site")):
			with self.subTest(start):
				panel = source[source.index(f"async function {start}("):]
				panel = panel[:panel.index("\n}\n")]
				head = panel[panel.index('className: "convert-group-head"'):]
				self.assertIn(f"...[siteOwnerChip({site})].filter(Boolean),", head[:head.index('className: "export-site-action"')])
				searched = panel[panel.index("const searchOf = " if start == "openConvertSettings" else "node.dataset.search = ["):]
				self.assertIn(f"siteOwnerText({site})", searched.split("\n")[0])

	def test_ai_chats_shows_and_finds_whose_a_site_is(self):
		"""AI chats too, but for Solution AI, which is no site's: no chip, and not found as one with none set"""
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		panel = source[source.index("async function openAiChatsSettings("):]
		panel = panel[:panel.index("\n}\n")]
		self.assertIn("const owned = name ? ownedSite(name, server) : null;", panel)
		head = panel[panel.index('className: "convert-group-head"'):]
		self.assertIn("...[owned && siteOwnerChip(owned)].filter(Boolean),", head[:head.index('className: "aichat-total"')])
		self.assertIn('node.dataset.search = [label, owned ? siteOwnerText(owned) : "",', panel)

	def test_usage_shows_and_finds_whose_a_site_is(self):
		"""Usage: the chip in place of Admin, beside the user who made it, and not twice for one who has their own alone"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		self.assertIn("const owner = usageOwnerChip(line, item.user, owned);", source)
		self.assertIn('"data-owner": owner }, line,', source)
		self.assertIn('(unit.dataset.owner || "")', source[source.index("function applyUsageFilter("):source.index('$("#usage-filter").addEventListener("input"')])
		code = source[source.index("function usageOwnerChip("):source.index("function usageSection(")]
		harness = """
const siteOwnerChip = (site) => site.given_to || site.customer ? "chip" : null, siteOwnerText = () => "words";
const drawn = (madeBy, site) => {
	let found = "maker";
	const maker = { before: () => { found = "chip maker"; }, replaceWith: () => { found = "chip"; } };
	if (usageOwnerChip({ querySelector: () => maker }, madeBy, site) !== "words") throw new Error("words");
	return found;
};
for (const [madeBy, site, wanted] of [["", { customer: "Arena" }, "chip"], ["", {}, "maker"], ["Jens", { given_to: ["Jens"] }, "maker"],
	["Jens", { given_to: ["Jens", "Lise"] }, "chip maker"], ["Jens", { customer: "Arena" }, "chip maker"]]) {
	if (drawn(madeBy, site) !== wanted) throw new Error(`${madeBy} ${JSON.stringify(site)}: ${drawn(madeBy, site)}`);
}
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_mail_and_dns_search_finds_a_domain_by_its_owners_kind(self):
		"""Typing user in Mail or DNS listed nothing, as own listed our own: user and customer find their domains too,
		and not those with none set"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		code = source[source.index("function dnsOwnerOf("):source.index("// Its name, and whose it is on a line under it")]
		harness = """
const words = (zone) => dnsOwnerWords(zone);
const found = (zone, word) => words(zone).includes(word);
if (!found({ given_to: ["Jens"] }, "user") || !found({ given_to: ["Jens"] }, "jens")) throw new Error("user: " + words({ given_to: ["Jens"] }));
if (!found({ owner: { kind: "customer", customer: "AP Biler" } }, "customer")) throw new Error("customer");
if (!found({ owner: { kind: "own" } }, "own")) throw new Error("own");
if (found({ owner: { kind: "own" } }, "user") || found({ owner: { kind: "customer", customer: "Arena" } }, "user")) throw new Error("not a user's");
// None set: not lists them, and none of the others
if (!found({}, "not")) throw new Error("none: " + words({}));
if (found({ given_to: ["Jens"] }, "not") || found({ owner: { kind: "own" } }, "not") || found({ owner: { kind: "customer", customer: "Arena" } }, "not")) throw new Error("not: one set");
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_a_database_has_its_users_else_its_sites_owner(self):
		"""Given by name or made by a user: theirs; else whose the site it runs under is; an administrator's own: nothing"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		code = "".join(source[source.index(start):source.index(end)] for start, end in (
			("function dnsOwnerOf(", "// Its name, and whose it is on a line under it"), ("function siteDomainOwner(", "// Whose a site is, beside its name"),
			("function sqlOwner(", "function sqlOwnerChip(")))
		harness = """
const dnsAscii = (name) => new URL("http://" + name).hostname;
let domainOwners = { "example.com": { owner: { kind: "customer", customer: "Arena" } } };
const allSites = [{ name: "shop.example.com", environments: [] }];
const data = { given_to: { given: ["Jens"] }, made_by: { made: "Lise", mine: "Martin" }, user_made: ["made"] };
const usage = { shop_db: [{ site: "shop.example.com" }], mine: [{ site: "other.dk" }] };
const text = (name) => sqlOwner({ name }, data, usage)?.text || "";
for (const [name, wanted] of [["given", "Jens"], ["made", "Lise"], ["shop_db", "Arena"], ["mine", ""]]) {
	if (text(name) !== wanted) throw new Error(name + ": " + text(name));
}
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
