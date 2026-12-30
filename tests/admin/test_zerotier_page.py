"""Settings, Software, ZeroTier: the two Centrals' answers made alike (lib/zerotier_central.py), and the page's own"""
import ast
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest import mock
import urllib.error

import flask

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

	def test_what_is_edited_of_a_network(self):
		"""A Central's network could only be given another name and range"""
		six = {"ipRangeStart": "fd00::1", "ipRangeEnd": "fd00::ff"}
		pool, dns = {"ipRangeStart": "10.60.0.100", "ipRangeEnd": "10.60.0.200"}, {"domain": "example.com", "servers": ["10.60.0.1"]}
		for edition, key in central.POOLS.items():
			config = {"name": "Office", "mtu": 2800, "routes": [{"target": "10.60.0.0/24"}], key: [{"ipRangeStart": "10.60.0.1", "ipRangeEnd": "10.60.0.254"}, six], "dns": {"domain": "", "servers": None}, "enableBroadcast": True}
			shown = central.network(edition, "t" * 32, NWID, opener=Answers({"name": "Office", "config": config}))
			self.assertEqual(shown, {"name": "Office", "subnet": "10.60.0.0/24", "pool": None, "dns": {"domain": "", "servers": []}, "broadcast": True, "routes": []})
			self.assertEqual(central.network(edition, "t" * 32, NWID, opener=Answers({"config": {**config, key: [pool]}}))["pool"], {"start": "10.60.0.100", "end": "10.60.0.200"})
			asked = Answers({"config": config}, {})
			central.change_network(edition, "t" * 32, NWID, "Office", "10.60.0.0/24", pool=pool, dns=dns, broadcast=False, opener=asked)
			changed = {key: [pool, six], "dns": dns, "enableBroadcast": False}
			self.assertEqual(asked.asked[1][3], {"config": {**config, **changed}} if edition == "legacy" else {"name": "Office", "config": changed})

	def test_a_members_address_is_chosen(self):
		asked = Answers()
		central.set_member("legacy", "t" * 32, NWID, NODE, name="Laptop", addresses=["10.60.0.9", "fd00::9"], opener=asked)
		central.set_member("new", "t" * 32, NWID, NODE, name="Laptop", addresses=["10.60.0.9", "fd00::9"], opener=asked)
		self.assertEqual([item[3] for item in asked.asked], [{"config": {"ipAssignments": ["10.60.0.9", "fd00::9"]}, "name": "Laptop"}, {"name": "Laptop", "ipv4Assignments": ["10.60.0.9"]}])

	def test_routes_are_changed_and_the_rest_kept(self):
		own, six, old, odd = {"target": "10.60.0.0/24"}, {"target": "fd00::/64", "via": "fd00::1"}, {"target": "10.1.0.0/16", "via": "10.60.0.1"}, {"target": "192.168.7.0/24", "via": "10.99.0.1"}
		config = {"name": "Office", "mtu": 2800, "rules": [{"type": "ACTION_ACCEPT"}], "routes": [old, own, six, odd]}
		new, checked = {"target": "10.2.0.0/16", "via": "10.60.0.1"}, []

		def clean(routes, subnet):
			checked.append((routes, subnet))
			return routes
		self.assertEqual(central.routes("legacy", "t" * 32, NWID, opener=Answers({"config": config})), [old, odd])
		for edition in central.EDITIONS:
			asked = Answers({"config": config}, {})
			# One edited in its place; one that is there already is not checked again
			self.assertEqual(central.set_routes(edition, "t" * 32, NWID, [old, odd], [new, odd], clean, opener=asked), [new, odd])
			self.assertEqual(checked.pop(), ([new], "10.60.0.0/24"))
			routes = [own, six, new, odd]
			self.assertEqual(asked.asked[1][3], {"config": {**config, "routes": routes} if edition == "legacy" else {"routes": routes}})
		for was, wanted, setup in (([old], [], config), ([old, odd], [old, odd, old], config), ([], [new], {})):
			asked = Answers({"config": setup})
			with self.assertRaises(central.CentralError):
				central.set_routes("legacy", "t" * 32, NWID, was, wanted, clean, opener=asked)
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


class CentralRouteTests(unittest.TestCase):
	"""What the page sends, checked before it goes to Central; what is there already is neither checked nor sent again"""

	def setUp(self):
		names = {"zerotier_member_values", "zerotier_central_network", "zerotier_central_values", "api_zerotier_central_one", "zerotier_central_addresses", "api_zerotier_central_member"}
		app = flask.Flask("test")
		space = {"app": app, "request": flask.request, "jsonify": flask.jsonify, "abort": flask.abort, "re": re, "require_admin": lambda: None, "harbor_modules": lambda: None,
			"audit": lambda text: None, "error": lambda text, code=400: (flask.jsonify(error=text), code), "_zerotier_central": central}
		exec(compile(ast.Module([node for node in ast.parse(APP).body if isinstance(node, ast.FunctionDef) and node.name in names], []), "app.py", "exec"), space)
		self.client, self.sent = app.test_client(), []
		self.config = {"name": "Office", "routes": [{"target": "10.60.0.0/24"}, {"target": "10.1.0.0/16", "via": "10.60.0.1"}], "ipAssignmentPools": [{"ipRangeStart": "10.60.0.1", "ipRangeEnd": "10.60.0.254"}],
			"dns": {"domain": "", "servers": None}, "enableBroadcast": True}
		self.members = [{"nodeId": NODE, "name": "Router", "config": {"authorized": True, "ipAssignments": ["10.60.0.1", "fd00::1"]}}, {"nodeId": "1111111111", "name": "Laptop", "config": {"ipAssignments": ["10.60.0.9"]}}]

		def call(edition, token, method, endpoint, body=None, opener=None):
			if method != "GET":
				return self.sent.append((endpoint.split(NWID)[1], body)) or {}
			return self.members if endpoint.endswith("/member") else {"config": self.config}
		for patch in (mock.patch.object(central, "call", call), mock.patch.object(central, "load", lambda: {"legacy": {"token": "t"}})):
			patch.start()
			self.addCleanup(patch.stop)

	def put(self, path, **values):
		self.sent.clear()
		return self.client.put(f"/api/zerotier/central/legacy/networks/{NWID}{path}", json=values).status_code

	def test_a_network(self):
		same = {"name": "Office", "subnet": "10.60.0.0/24", "pool": None, "dns": {"domain": "", "servers": []}, "broadcast": True}
		self.assertEqual(self.put("", **same), 200)
		self.assertEqual(self.sent, [("", {"config": self.config})])
		self.assertEqual(self.put("", **{**same, "pool": {"start": "10.60.0.50", "end": "10.60.0.90"}, "broadcast": False, "dns": {"domain": "example.com", "servers": ["10.60.0.1"]}}), 200)
		self.assertEqual(self.sent[0][1]["config"], {**self.config, "ipAssignmentPools": [{"ipRangeStart": "10.60.0.50", "ipRangeEnd": "10.60.0.90"}], "enableBroadcast": False, "dns": {"domain": "example.com", "servers": ["10.60.0.1"]}})
		# A route goes through an address in the old range
		for wrong in ({"subnet": "10.61.0.0/24"}, {"pool": {"start": "10.9.0.1", "end": "10.9.0.2"}}, {"dns": {"domain": "example.com", "servers": []}}):
			self.assertEqual((self.put("", **{**same, **wrong}), self.sent), (409, []), wrong)
		self.config["routes"].pop()
		self.assertEqual(self.put("", **{**same, "subnet": "10.61.0.0/24"}), 200)
		self.assertEqual(self.sent[0][1]["config"]["ipAssignmentPools"], [{"ipRangeStart": "10.61.0.1", "ipRangeEnd": "10.61.0.254"}])

	def test_a_members_address(self):
		self.assertEqual(self.put("/members/1111111111", name="Laptop", addresses=["10.60.0.26"]), 200)
		self.assertEqual(self.sent, [("/member/1111111111", {"config": {"ipAssignments": ["10.60.0.26"]}, "name": "Laptop"})])
		self.assertEqual(self.put("/members/" + NODE, name="Gateway", addresses=["10.60.0.1"]), 200)
		self.assertEqual(self.sent[0][1], {"name": "Gateway"})
		for node, addresses in (("1111111111", ["10.60.0.1"]), ("1111111111", ["10.9.0.1"]), (NODE, ["10.60.0.2"])):
			self.assertEqual((self.put("/members/" + node, addresses=addresses), self.sent), (409, []), addresses)
		self.assertEqual(self.put("/members/1111111111", addresses=[]), 200)
		self.assertEqual(self.sent[0][1], {"config": {"ipAssignments": []}})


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
		start = SOURCE.index("function zerotierRoutes(")
		script = """let asked, sent; const pressed = [], el = () => "", vpnLine = el, vpnSure = el;
const vpnIcon = (icon, tone, title, onclick) => pressed.push(onclick), askServerTool = (tool, options) => { asked = options; };
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
const network = { members: [], routes: [{ target: "a", via: "1", here: true }, { target: "b", via: "2" }] };
const { add } = zerotierRoutes(network, "x", { here: true, save: (routes) => { sent = routes; } });
const out = [], form = (value) => ({ querySelector: () => ({ value }) }), values = { zt_target: { value: " c " }, zt_via: { value: "9" } };
add[2](); out.push(asked.route || null); asked.submit(values, form("here")); out.push(sent);
pressed[0](); out.push(asked.route.target); asked.submit(values, form("member")); out.push(sent); console.log(JSON.stringify(out));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		one, two, new = {"target": "a", "via": "here"}, {"target": "b", "via": "2"}, {"target": "c", "via": "here"}
		self.assertEqual(said, [None, [one, two, new], "a", [{"target": "c", "via": "9"}, two]])

	def test_a_network_joined_shows_what_is_taken_and_can_be_changed(self):
		"""Only Copy and Leave: ZeroTier's own client shows the routes and has the switches"""
		start = SOURCE.index("const openJoinedNetworks = ")
		script = """let asked, sent; const el = () => ({ setAttribute() {}, append() {}, classList: { add() {} } }), svgIcon = el, zerotierState = () => ["Connected", "ok"], copyId = () => ({ title: "copy" });
const vpnCount = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`, lines = [], vpnLine = (icon, name, sub, chip, kind, buttons) => lines.push([name, sub, chip, buttons.length]);
let press; const tonedButton = el, vpnIcon = (icon, tone, title, onclick) => { if (icon === "sliders") press = onclick; return {}; }, askServerTool = (tool, options) => { asked = options; }, zerotierDo = (path, options) => { sent = [path, options.json]; };
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
const network = { id: "n1", name: "Office", addresses: ["10.60.0.9/24"], device: "zt0", mac: "", type: "private", mtu: 2800, dns: { domain: "", servers: [] }, choice: "own", routes: ["b"],
	managed: [{ target: "a", via: "", taken: true }, { target: "b", via: "1", taken: false }, { target: "0.0.0.0/0", via: "1", taken: true }] };
joinedNetwork({}, {}, network, copyId); press();
const form = (value) => ({ querySelector: () => ({ value }) }), values = { zt_public: { checked: true }, zt_default: { checked: true } };
asked.submit(values, form("own")); const own = sent; asked.submit({}, form("all")); const all = sent;
joinedNetwork({}, {}, { ...network, managed: undefined }, copyId); console.log(JSON.stringify([lines, own, all]));"""
		lines, own, every = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(lines, [["a", "The network's own addresses", "In use", 0], ["b", "Through 1", "Not in use", 0], ["Everything (0.0.0.0/0)", "Through 1", "In use", 0],
			["Office", "n1 · 10.60.0.9/24 · 1 of 2 routes to other networks in use", "Connected", 4],
			# A member with an older Harbor: nothing to press that it could not do
			["Office", "n1 · 10.60.0.9/24 · zt0 · 1 route to other networks not in use", "Connected", 2]])
		self.assertEqual(own, ["/networks/n1", {"routes": "own", "public": True, "default": False}])
		self.assertEqual(every, ["/networks/n1", {"routes": "all", "public": False, "default": False}])

	def test_the_server_is_not_removed_from_its_own_network(self):
		start = SOURCE.index("function zerotierMembers(")
		script = """const ZT_COLUMNS = [], el = () => "", zerotierMac = el, vpnSeen = el, vpnVersion = el, vpnSystem = el, vpnTable = (columns, rows) => rows, vpnIcon = (icon) => icon, tonedButton = (text) => text;
""" + SOURCE[start:SOURCE.index("\n}\n", start) + 3] + """
const member = { id: "1", addresses: [], authorized: true };
console.log(JSON.stringify(zerotierMembers([{ ...member, here: true }, member], "n", "x", { edit: () => {} }).map((row) => row.buttons)));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(said, [["pencil"], ["ban", "pencil", "trash"]])

	def test_the_page_opens_on_central_where_the_server_has_nothing(self):
		"""It opened on Set up ZeroTier, with the networks in Central a click away; the part clicked is still kept"""
		parts = SOURCE[SOURCE.index("function vpnParts("):]
		drawn = SOURCE[SOURCE.index("function drawZerotier("):]
		script = """let shown; const tabs = { children: [], replaceChildren(...all) { this.children = all; } }, svgIcon = () => "", $ = (name) => name.endsWith("tabs") ? tabs : { replaceChildren: (card) => { shown = card; } };
const el = (tag, props) => ({ ...props, dataset: {}, classList: { toggle() {} }, setAttribute() {} });
const addFirstCard = () => el(), panelEmpty = () => "server", panelEmptyButton = el, vpnAccountHere = () => true, centralCards = () => ["central"], vpnCard = () => { const card = el(); card.append = () => {}; return "server"; }, tonedButton = el;
const vpnShown = {};
""" + parts[:parts.index("\n}\n") + 3] + drawn[:drawn.index("\n}\n") + 3] + """
const out = [], one = (connected) => ({ new: { connected, networks: [] } }), none = { installed: false }, stopped = { installed: true, running: false, role: "client", networks: [], hosted: [] };
for (const [status, accounts] of [[none, one(true)], [none, one(false)], [none, { failed: "x" }], [stopped, one(true)]]) { drawZerotier(status, accounts); out.push(shown); }
drawZerotier(none, one(true)); tabs.children[0].onclick(); drawZerotier(none, one(true)); out.push(shown); console.log(JSON.stringify(out));"""
		said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(said, ["central", "server", "server", "server", "server"])

	def test_every_route_asks_for_an_administrator(self):
		routes = re.findall(r'@app\.route\("/api/(?:server/)?zerotier[^\n]*\n(def \w+\(.*?)\n\n\n', APP, re.S)
		self.assertEqual(len(routes), 16)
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
