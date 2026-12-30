"""Settings, Software, NetBird: the account's API (lib/netbird_account.py), and the page's own"""
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import urllib.error

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("netbird_account", ROOT / "lib/netbird_account.py")
account = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(account)
APP = (ROOT / "admin/app.py").read_text()
SOURCE = (ROOT / "admin/static/app.js").read_text()
SETTINGS = {"url": "https://netbird.example.com", "token": "t" * 40}


class Answers:
	"""What NetBird is asked, and what it answers; a number is an error's"""

	def __init__(self, *answers):
		self.answers, self.asked = list(answers), []

	def __call__(self, request, timeout):
		self.asked.append((request.get_method(), request.full_url, json.loads(request.data) if request.data else None))
		self.token = request.get_header("Authorization")
		answer = self.answers.pop(0) if self.answers else {}
		if isinstance(answer, int):
			raise urllib.error.HTTPError(request.full_url, answer, "", {}, io.BytesIO(b"{}"))
		return io.BytesIO(json.dumps(answer).encode())


class AccountTests(unittest.TestCase):
	def test_the_peers_with_those_waiting_first(self):
		asked = Answers([{"id": "a", "name": "web", "ip": "100.90.0.4", "connected": True, "groups": [{"name": "All"}, {"name": "Servers"}]},
			{"id": "b", "hostname": "zpc", "ip": "100.90.0.7", "approval_required": True, "groups": None}])
		found = account.peers(SETTINGS, opener=asked)
		self.assertEqual([(peer["name"], peer["waiting"], peer["groups"]) for peer in found], [("zpc", True, []), ("web", False, ["Servers"])])
		self.assertEqual((asked.asked[0][1], asked.token), ("https://netbird.example.com/api/peers", "Token " + "t" * 40))

	def test_the_accounts_range(self):
		peers = [{"address": ""}, {"address": "100.90.3.4"}]
		self.assertEqual(account.network(SETTINGS, peers, opener=Answers([{"settings": {"network_range": "100.90.0.0/20"}}])), "100.90.0.0/20")
		self.assertEqual(account.network(SETTINGS, peers, opener=Answers(403)), "100.90.0.0/16")
		self.assertEqual(account.network(SETTINGS, [], opener=Answers([])), "")

	def test_a_rename_keeps_the_rest_and_never_approves(self):
		asked = Answers({"name": "web", "ssh_enabled": True, "login_expiration_enabled": False, "inactivity_expiration_enabled": True, "approval_required": True})
		account.set_peer(SETTINGS, "a/b", "shop", opener=asked)
		self.assertEqual(asked.asked[1], ("PUT", "https://netbird.example.com/api/peers/a%2Fb",
			{"name": "shop", "ssh_enabled": True, "login_expiration_enabled": False, "inactivity_expiration_enabled": True}))
		asked = Answers({"name": "web"})
		account.set_peer(SETTINGS, "a", approve=True, opener=asked)
		self.assertEqual((asked.asked[1][2]["name"], asked.asked[1][2]["approval_required"]), ("web", False))

	def test_a_key_for_one_server_once(self):
		asked = Answers({"key": "K"})
		self.assertEqual(account.new_key(SETTINGS, "web", opener=asked), "K")
		self.assertEqual((asked.asked[0][2]["type"], asked.asked[0][2]["usage_limit"]), ("one-off", 1))
		with self.assertRaisesRegex(account.NetbirdError, "no setup key"):
			account.new_key(SETTINGS, "web", opener=Answers({}))

	def test_a_refused_token_says_so(self):
		with self.assertRaisesRegex(account.NetbirdError, "token was not taken"):
			account.peers(SETTINGS, opener=Answers(401))

	def test_the_token_stays_with_its_server(self):
		self.assertEqual(account.validate({"url": SETTINGS["url"] + "/", "token": ""}, SETTINGS), SETTINGS)
		for data in ({"url": "https://other.example.com", "token": ""}, {"url": "http://netbird.example.com", "token": "t" * 40}, {"token": "short"}, {"token": "a\nb" * 10}):
			with self.assertRaises(ValueError):
				account.validate(data, SETTINGS)
		self.assertIsNone(account.SameServer().redirect_request(None, None, 302, "", {}, "https://other.example.com"))

	def test_the_token_is_roots_alone(self):
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "secrets/netbird.json"
			account.save(SETTINGS, path)
			self.assertEqual(path.stat().st_mode & 0o777, 0o600)
			self.assertEqual(account.load(path), SETTINGS)
			account.remove(path)
			self.assertEqual(account.load(path), {})


class PageTests(unittest.TestCase):
	def test_every_route_asks_for_an_administrator(self):
		routes = re.findall(r'@app\.route\("/api/(?:server/)?netbird[^\n]*\n(def \w+\(.*?)\n\n\n', APP, re.S)
		self.assertEqual(len(routes), 4)
		for body in routes:
			self.assertRegex(body, r"require_admin\(\)|netbird_do\(")
		body = APP[APP.index("def netbird_do("):]
		self.assertIn("require_admin()", body[:body.index("\n\n\n")])

	def test_the_account_is_the_masters_and_the_client_each_servers(self):
		paths = re.search(r"const MASTER_PATHS = \[(.*?)\];", SOURCE, re.S)[1]
		self.assertIn('"/api/netbird/"', paths)
		self.assertNotIn('"/api/server/netbird', paths)

	def test_a_dialog_opens_whatever_another_is_given(self):
		"""Every dialog's words are made as one opens: ZeroTier's list of known networks stopped at NetBird's account"""
		start = SOURCE.index("const setup = {", SOURCE.index("function askServerTool("))
		script = "\n".join([
			re.search(r"^const netbirdHost = .*$", SOURCE, re.M)[0],
			"const ZT_CUT_TEXT = '', ZT_TOKEN_FROM = {}, postgresPasswordFields = null, passwordFields = null;",
			"const titles = (tool, options) => {", SOURCE[start:SOURCE.index("\n\t}[tool];", start)] + "\n\t}[tool];", "\treturn setup[1];\n};",
			"""for (const [tool, options] of [["zt_install", {}], ["zt_central", { edition: "new", account: {} }], ["zt_central", { choices: [] }], ["zt_join", { known: [{ id: "1" }] }], ["zt_join", { known: [] }], ["zt_node", { name: "x" }], ["zt_member", { member: { id: "1" } }], ["nb_connect", { known: false, account: {} }],
				["nb_connect", { known: true, account: { url: "https://netbird.example.com" } }], ["nb_change", { status: {} }], ["samba_on", {}],
				["zt_hosted", {}], ["zt_hosted_member", { member: { id: "1" } }], ["zt_route", { name: "x" }], ["zt_route", { name: "x", route: {} }]]) console.log(titles(tool, options));"""])
		found = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(found.returncode, 0, found.stderr)
		self.assertEqual(len(found.stdout.splitlines()), 15)

	def test_the_setup_key_is_never_an_argument(self):
		body = APP[APP.index('if tool in ("nb_connect", "nb_change"):'):]
		body = body[:body.index('if tool == "samba_off"')]
		self.assertIn('env["HARBOR_NETBIRD_KEY"]', body)
		self.assertNotIn("key", body[body.index('return "Connect to NetBird"'):])

	def test_a_card_alone_is_not_stretched(self):
		"""The list has a least height, which one card was drawn out to fill"""
		self.assertRegex((ROOT / "admin/static/style.css").read_text(), r"\n\.vpn-list \{[^}]*align-content: start;")


if __name__ == "__main__":
	unittest.main()
