"""Settings, Software, ZeroTier: the two Centrals' answers made alike (lib/zerotier_central.py), and the page's own"""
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
SPEC = importlib.util.spec_from_file_location("zerotier_central", ROOT / "lib/zerotier_central.py")
central = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(central)
APP = (ROOT / "admin/app.py").read_text()
SOURCE = (ROOT / "admin/static/app.js").read_text()
STYLE = (ROOT / "admin/static/style.css").read_text()
NWID, NODE = "8056c2e21c000001", "a1b2c3d4e5"


class Answers:
	"""What a Central is asked, and what it answers; a number is an error's"""

	def __init__(self, *answers):
		self.answers, self.asked = list(answers), []

	def __call__(self, request, timeout):
		self.asked.append((request.get_method(), request.full_url, request.get_header("Authorization"), json.loads(request.data) if request.data else None))
		answer = self.answers.pop(0) if self.answers else {}
		if isinstance(answer, int):
			raise urllib.error.HTTPError(request.full_url, answer, "", {}, io.BytesIO(b"{}"))
		return io.BytesIO(json.dumps(answer).encode())


class CentralTests(unittest.TestCase):
	def test_networks_alike(self):
		legacy = Answers([{"id": NWID, "config": {"name": "Office", "routes": [{"target": "10.60.0.0/24", "via": None}]}, "authorizedMemberCount": 2, "totalMemberCount": 3}])
		found = central.networks("legacy", "t" * 32, opener=legacy)[0]
		self.assertEqual((found["name"], found["subnets"], found["members"], found["waiting"]), ("Office", ["10.60.0.0/24"], 2, 1))
		self.assertEqual(legacy.asked[0][1:3], ("https://api.zerotier.com/api/v1/network", "token " + "t" * 32))
		new = Answers({"items": [{"id": NWID, "name": "Office", "networkGroupName": "Main", "stats": {"authorizedDevices": 2, "notAuthorizedDevices": 1}}]})
		found = central.networks("new", "t" * 32, opener=new)[0]
		self.assertEqual((found["name"], found["group"], found["members"], found["waiting"]), ("Office", "Main", 2, 1))
		self.assertEqual(new.asked[0][1:3], ("https://central.zerotier.com/api/v2/network?stats=true", "Bearer " + "t" * 32))

	def test_members_alike(self):
		now = central.milliseconds("2026-12-29T12:00:00Z")
		one = central.shown_member("legacy", {"nodeId": NODE, "name": "Laptop", "config": {"authorized": True, "ipAssignments": ["10.60.0.9"]}, "lastSeen": now - 60000,
			"physicalAddress": "192.0.2.7", "clientVersion": "1.16.2", "os": "macos", "arch": "unknown"}, now)
		two = central.shown_member("new", {"deviceId": NODE, "name": "Laptop", "status": "authorized", "ipv4Assignments": ["10.60.0.9"], "ipv6Assignments": [],
			"lastSeen": {"192.0.2.9/1": "2026-12-01T12:00:00Z", "192.0.2.7/9993": "2026-12-29T11:59:00.000000000Z"}, "lastSeenIp": "192.0.2.7", "agentVersion": "1.16.2", "os": "macos", "arch": "unknown"}, now)
		self.assertEqual(one, two)
		self.assertTrue(one["online"])
		self.assertEqual((one["os"], one["arch"]), ("macos", ""))

	def test_one_that_has_not_asked_is_added_and_let_in(self):
		asked = Answers(404, [], {})
		central.set_member("new", "t" * 32, NWID, NODE, authorized=True, opener=asked)
		self.assertEqual([item[1].split(NWID)[1] for item in asked.asked], [f"/member/{NODE}/authorize", "/member", f"/member/{NODE}/authorize"])
		legacy = Answers()
		central.set_member("legacy", "t" * 32, NWID, NODE, authorized=False, opener=legacy)
		self.assertEqual(legacy.asked[0][3], {"config": {"authorized": False}})

	def test_a_network_is_made_private_with_its_range(self):
		pool = [{"ipRangeStart": "10.60.0.1", "ipRangeEnd": "10.60.0.254"}]
		legacy = Answers({"id": NWID, "config": {"routes": [{"target": "10.60.0.0/24", "via": None}]}})
		self.assertEqual(central.create_network("legacy", "t" * 32, "Office", "10.60.0.0/24", opener=legacy), NWID)
		self.assertEqual([item[:2] for item in legacy.asked], [("POST", "https://api.zerotier.com/api/v1/network")])
		config = legacy.asked[0][3]["config"]
		self.assertEqual((config["name"], config["private"], config["ipAssignmentPools"], config["v4AssignMode"]), ("Office", True, pool, {"zt": True}))
		new = Answers({"id": NWID, "config": {"v4Subnet": "10.60.0.0/24"}})
		central.create_network("new", "t" * 32, "Office", "10.60.0.0/24", "group1", opener=new)
		self.assertEqual([item[:2] for item in new.asked], [("POST", "https://central.zerotier.com/api/v2/network-group/group1/network")])
		body = new.asked[0][3]
		self.assertEqual((body["name"], body["config"]["private"], body["config"]["v4Subnet"], body["config"]["v4IpAssignmentPools"]), ("Office", True, "10.60.0.0/24", pool))

	def test_one_made_without_its_range_is_given_it(self):
		asked = Answers({"id": NWID, "config": {"name": "Office"}}, {"id": NWID, "config": {"name": "Office"}}, {})
		central.create_network("legacy", "t" * 32, "Office", "10.60.0.0/24", opener=asked)
		self.assertEqual([item[0] for item in asked.asked], ["POST", "GET", "POST"])
		self.assertEqual(asked.asked[2][3]["config"]["routes"], [{"target": "10.60.0.0/24", "via": None}])

	def test_a_changed_network_keeps_the_rest_of_its_setup(self):
		other, far = {"target": "192.168.7.0/24", "via": "10.60.0.2"}, {"ipRangeStart": "10.99.0.5", "ipRangeEnd": "10.99.0.9"}
		config = {"name": "Office", "private": True, "mtu": 2800, "dns": {"domain": "example.com"}, "rules": [{"type": "ACTION_ACCEPT"}], "routes": [{"target": "10.60.0.0/24", "via": None}, other],
			"ipAssignmentPools": [{"ipRangeStart": "10.60.0.50", "ipRangeEnd": "10.60.0.90"}, far]}
		named = Answers({"config": config}, {})
		central.change_network("legacy", "t" * 32, NWID, "Shop", "10.60.0.0/24", opener=named)
		self.assertEqual(named.asked[1][3], {"config": {**config, "name": "Shop"}})
		moved = Answers({"config": config}, {})
		central.change_network("legacy", "t" * 32, NWID, "Office", "10.61.0.0/24", opener=moved)
		sent = moved.asked[1][3]["config"]
		self.assertEqual(sent["routes"], [{"target": "10.61.0.0/24", "via": None}, other])
		self.assertEqual(sent["ipAssignmentPools"], [{"ipRangeStart": "10.61.0.1", "ipRangeEnd": "10.61.0.254"}, far])
		self.assertEqual({key: sent[key] for key in ("mtu", "dns", "rules", "private")}, {key: config[key] for key in ("mtu", "dns", "rules", "private")})
		new = Answers({"name": "Office", "config": {"v4Subnet": "10.60.0.0/24"}}, {})
		central.change_network("new", "t" * 32, NWID, "Shop", "10.60.0.0/24", opener=new)
		self.assertEqual(new.asked[1][3], {"name": "Shop"})

	def test_a_setup_that_was_not_read_is_not_written_over(self):
		asked = Answers({})
		with self.assertRaises(central.CentralError):
			central.change_network("legacy", "t" * 32, NWID, "Shop", opener=asked)
		self.assertEqual(len(asked.asked), 1)

	def test_a_network_is_deleted(self):
		for edition in central.EDITIONS:
			asked = Answers()
			central.delete_network(edition, "t" * 32, NWID, opener=asked)
			self.assertEqual(asked.asked[0][:2], ("DELETE", f"{central.EDITIONS[edition]['api']}/network/{NWID}"))

	def test_a_member_gone_already_is_removed(self):
		for edition in central.EDITIONS:
			central.remove_member(edition, "t" * 32, NWID, NODE, opener=Answers(404))
			with self.assertRaises(central.CentralError):
				central.remove_member(edition, "t" * 32, NWID, NODE, opener=Answers(403))

	def test_a_refused_token_says_so(self):
		with self.assertRaisesRegex(central.CentralError, "token was not taken"):
			central.networks("new", "t" * 32, opener=Answers(401))
		for token in ("", "short", "with a space in the middle of it", "line\nbreak" * 4):
			with self.assertRaises(ValueError):
				central.validate({"token": token})

	def test_the_tokens_are_roots_alone(self):
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "secrets/zerotier.json"
			central.save({"new": {"token": "t" * 32}}, path)
			self.assertEqual(path.stat().st_mode & 0o777, 0o600)
			self.assertEqual(list(central.load(path)), ["new"])
			central.save({}, path)
			self.assertFalse(path.exists())


class PageTests(unittest.TestCase):
	def test_a_server_that_leaves_is_off_the_centrals_members_too(self):
		start = SOURCE.index("const centralOf = ")
		end = SOURCE.index("async function joinZerotier(", start)
		script = '''const ZT = "/own", ZT_CENTRAL = "/central"; let refuse = false, out = [];
const vpnSure = async (title, message, ok, action) => { out.push(message.includes("removed from its members in New Central")); await action(); };
const api = async (path, options) => { out.push(options.method + " " + path); if (refuse && path.startsWith("/central")) throw new Error("no"); };
const toast = (text, kind) => out.push(kind), openZerotier = async () => out.push("drawn");
''' + SOURCE[start:end] + '''
let removal; const askServerTool = (tool, options) => { removal = options; };
(async () => { const accounts = { legacy: { name: "Legacy", networks: [] }, new: { name: "New Central", networks: [{ id: "n1" }] } }, me = { address: "a1" };
await leaveZerotier(me, accounts, { id: "n1" }); await leaveZerotier(me, accounts, { id: "n2" }); await leaveZerotier(me, { failed: "x" }, { id: "n1" });
removeZerotier({ address: "a1", member_of: ["n1", "n2"], networks: [], hosted: [] }, accounts); out.push(removal.names); await removal.after();
refuse = true; await leaveZerotier(me, accounts, { id: "n1" }); console.log(JSON.stringify(out)); })();'''
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		removed = "DELETE /central/new/networks/n1/members/a1"
		self.assertEqual(said, [True, "DELETE /own/networks/n1", removed, "ok", "drawn", False, "DELETE /own/networks/n2", "ok", "drawn",
			False, "DELETE /own/networks/n1", "ok", "drawn", ["n1"], removed, "ok", True, "DELETE /own/networks/n1", removed, "error", "drawn"])

	def test_a_route_is_edited_in_its_place(self):
		"""One could only be removed and added again"""
		start = SOURCE.index("	const askRoute = ")
		script = """let asked, sent; const network = { routes: [{ target: "a", via: "1", here: true }, { target: "b", via: "2" }] }, name = "x", here = true, status = {};
const routes = [{ target: "a", via: "here" }, { target: "b", via: "2" }], change = (json) => { sent = json.routes; }, askServerTool = (tool, options) => { asked = options; };
""" + SOURCE[start:SOURCE.index("\n\t} });", start) + 6] + """
const out = [], form = (value) => ({ querySelector: () => ({ value }) }), values = { zt_target: { value: " c " }, zt_via: { value: "9" } };
askRoute(0); out.push(asked.route.target); asked.submit(values, form("member")); out.push(sent);
askRoute(); out.push(asked.route || null); asked.submit(values, form("here")); out.push(sent); console.log(JSON.stringify(out));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		one, two, new = {"target": "a", "via": "here"}, {"target": "b", "via": "2"}, {"target": "c", "via": "here"}
		self.assertEqual(said, ["a", [{"target": "c", "via": "9"}, two], None, [one, two, new]])

	def test_the_server_is_not_removed_from_its_own_network(self):
		start = SOURCE.index("function zerotierMembers(")
		script = """const ZT_COLUMNS = [], el = () => "", zerotierMac = el, vpnSeen = el, vpnVersion = el, vpnSystem = el, vpnTable = (columns, rows) => rows, vpnIcon = (icon) => icon, tonedButton = (text) => text;
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
const member = { id: "1", addresses: [], authorized: true };
console.log(JSON.stringify(zerotierMembers([{ ...member, here: true }, member], "n", "x", { edit: () => {} }).map((row) => row.buttons)));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(said, [["pencil"], ["ban", "pencil", "trash"]])

	def test_every_route_asks_for_an_administrator(self):
		routes = re.findall(r'@app\.route\("/api/(?:server/)?zerotier[^\n]*\n(def \w+\(.*?)\n\n\n', APP, re.S)
		self.assertEqual(len(routes), 15)
		for body in routes:
			self.assertRegex(body, r"require_admin\(\)|zerotier_do\(|zerotier_central_network\(")
		for helper in ("zerotier_do", "zerotier_central_network"):
			body = APP[APP.index(f"def {helper}("):]
			self.assertIn("require_admin()", body[:body.index("\n\n\n")])

	def test_a_members_hardware_address(self):
		"""As ZeroTier's own list shows it"""
		start = SOURCE.index("function zerotierMac(")
		script = SOURCE[start:SOURCE.index("\n}\n", start) + 3] + f'console.log(zerotierMac("{NWID}", "{NODE}"), zerotierMac("x", "{NODE}"));'
		network, node = int(NWID, 16).to_bytes(8, "little"), bytes.fromhex(NODE)
		wanted = bytes([network[0] & 0xfe | 2, *(one ^ other for one, other in zip(node, network[1:]))]).hex(":")
		self.assertEqual(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout.strip(), wanted)

	def test_the_account_is_on_the_masters_page_alone(self):
		"""With a member chosen at the top its page showed the master's Central as if it were the member's own"""
		line = re.search(r"const vpnAccountHere = .*", SOURCE)[0]
		script = "let serverContext, currentUser; " + line + """
console.log(JSON.stringify([["", null, true], ["", null, false], ["two", {}, true], ["", {}, false], ["", {}, true]].map(([context, master, connected]) => {
	serverContext = context; currentUser = { member_of: master }; return vpnAccountHere(connected); })));"""
		self.assertEqual(json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout), [True, True, False, False, True])

	def test_no_function_of_the_page_is_written_over_by_another(self):
		"""Two of one name at the top of app.js: the last wins (a SQL login's owner was shown as a domain's)"""
		names = re.findall(r"^(?:async )?function (\w+)", SOURCE, re.M)
		self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [])

	def test_an_invitation_escapes_what_it_is_given(self):
		spec = importlib.util.spec_from_file_location("site_report", ROOT / "lib/site_report.py")
		report = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(report)
		html = report.zerotier_invite_html("harbor.example.com", "<b>Office</b>", NWID)
		self.assertIn(NWID, html)
		self.assertNotIn("<b>Office", html)

	def test_the_accounts_are_the_masters_and_the_rest_each_servers(self):
		paths = re.search(r"const MASTER_PATHS = \[(.*?)\];", SOURCE, re.S)[1]
		self.assertIn('"/api/zerotier/central"', paths)
		self.assertNotIn("/api/server/zerotier\"", paths)
		wide = re.search(r"const MASTER_WIDE_TABS = \[([^\]]*)\]", SOURCE)[1]
		self.assertNotIn("zerotier", wide)
		self.assertNotIn("#server-tab-zerotier", STYLE)


if __name__ == "__main__":
	unittest.main()
