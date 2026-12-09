"""Settings, Network: the networks with their names and VLANs, what each address is used by, and what is free
(lib/network.py, 1.0.238)"""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("vns_network", ROOT / "lib/network.py")
network = importlib.util.module_from_spec(spec)
spec.loader.exec_module(network)


def store():
	found = {"networks": [], "addresses": []}
	network.edit_network(found, {"name": "Public", "cidr": "192.0.2.32/28"})
	network.edit_network(found, {"name": "VLAN3", "cidr": "10.3.0.0/24", "vlan": 3, "gateway": "10.3.0.1"})
	network.edit_network(found, {"name": "DMZ", "cidr": "10.10.10.0/24", "vlan": "10"})
	return found


class NetworkTests(unittest.TestCase):
	def test_a_network_has_a_name_a_vlan_and_a_gateway_in_it(self):
		found = store()
		vlan3 = next(item for item in found["networks"] if item["name"] == "VLAN3")
		self.assertEqual((vlan3["cidr"], vlan3["vlan"], vlan3["gateway"]), ("10.3.0.0/24", 3, "10.3.0.1"))
		self.assertEqual(next(item for item in found["networks"] if item["name"] == "DMZ")["vlan"], 10)
		# Typed as an address in it: kept as the network
		network.edit_network(found, {"name": "LAN", "cidr": "192.168.88.1/24"})
		self.assertEqual(found["networks"][-1]["cidr"], "192.168.88.0/24")
		for wrong, said in (({"name": "", "cidr": "10.4.0.0/24"}, "name"), ({"name": "X", "cidr": "10.3.0.128/25"}, "overlaps"),
							({"name": "dmz", "cidr": "10.5.0.0/24"}, "named DMZ"), ({"name": "X", "cidr": "10.6.0.0/24", "vlan": 5000}, "VLAN"),
							({"name": "X", "cidr": "10.7.0.0/24", "gateway": "10.8.0.1"}, "not in"), ({"name": "X", "cidr": "10.0.0.0/8"}, "at most"),
							({"name": "X", "cidr": "nonsense"}, "prefix")):
			with self.subTest(wrong), self.assertRaisesRegex(ValueError, said):
				network.edit_network(found, wrong)

	def test_what_an_address_is_used_by_and_what_is_free(self):
		found = store()
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old kikayo"})
		network.edit_address(found, {"ip": "192.0.2.37", "name": "Old prod", "wan": "WAN3", "forward": "10.3.0.10", "ports": "80, 443"})
		known = network.known_servers({"test-01": {"host": "10.3.0.19", "public": "192.0.2.44"}, "old": {"kind": "windows", "share": "//10.3.0.10/d$/web"}},
									  own_name="harbor", own_addresses=["10.3.0.5"])
		seen = network.overview(found, known)
		vlan3 = next(item for item in seen["networks"] if item["name"] == "VLAN3")
		used = {item["ip"]: item for item in vlan3["used"]}
		self.assertEqual(sorted(used), ["10.3.0.1", "10.3.0.10", "10.3.0.12", "10.3.0.19", "10.3.0.5"])
		self.assertEqual(used["10.3.0.1"]["role"], "gateway")
		self.assertEqual(used["10.3.0.19"]["servers"][0]["name"], "test-01")
		self.assertEqual(used["10.3.0.10"]["forwarded_from"], [{"ip": "192.0.2.37", "name": "Old prod", "wan": "WAN3", "ports": "80,443"}])
		self.assertEqual(vlan3["next_free"], "10.3.0.2", "the first free one is offered")
		self.assertEqual(vlan3["free_ranges"][:2], [("10.3.0.2", "10.3.0.4"), ("10.3.0.6", "10.3.0.9")])
		self.assertEqual((vlan3["used_count"], vlan3["free_count"]), (5, 249))
		# Every address in its place, the network and broadcast address too, the free ones in a row as one line
		public = next(item for item in seen["networks"] if item["name"] == "Public")
		self.assertEqual([(item["ip"], item.get("last"), item.get("count")) for item in public["listed"]][:4],
						 [("192.0.2.32", None, None), ("192.0.2.33", None, None), ("192.0.2.34", "192.0.2.36", 3), ("192.0.2.37", None, None)])
		self.assertEqual(public["listed"][0]["role"], "network")
		self.assertEqual(public["listed"][-1]["role"], "broadcast")
		# No gateway in Public: its first address is offered as it, not said free
		self.assertEqual(next(item for item in public["listed"] if item["ip"] == "192.0.2.33").get("role"), "suggested")
		self.assertEqual(next(item for item in public["listed"] if item["ip"] == "192.0.2.44")["servers"][0]["name"], "test-01")
		# A /24 as a /28: its free ones as lines between its used ones (a free line was said under them, apart)
		self.assertEqual([(item["ip"], item.get("last") or item.get("role") or "") for item in vlan3["listed"]][:5],
						 [("10.3.0.0", "network"), ("10.3.0.1", "gateway"), ("10.3.0.2", "10.3.0.4"), ("10.3.0.5", ""), ("10.3.0.6", "10.3.0.9")])
		self.assertEqual(vlan3["listed"][-2], {"ip": "10.3.0.20", "last": "10.3.0.254", "free": True, "count": 235})

	def test_an_address_is_written_in_once_in_a_network_and_forwards_only_when_public(self):
		found = store()
		network.edit_address(found, {"ip": "10.10.10.100", "name": "mail"})
		for wrong, said in (({"ip": "10.10.10.100", "name": "again"}, "already"), ({"ip": "172.16.0.1", "name": "x"}, "none of the networks"),
							({"ip": "10.10.10.0", "name": "x"}, "network address"), ({"ip": "10.10.10.255", "name": "x"}, "broadcast"),
							({"ip": "10.10.10.7", "name": ""}, "used by"), ({"ip": "10.10.10.7", "name": "x", "wan": "WAN1"}, "Only a public"),
							({"ip": "192.0.2.40", "name": "x", "forward": "198.51.100.1"}, "internal"),
							({"ip": "192.0.2.40", "name": "x", "ports": "80,99999"}, "65535"), ({"ip": "192.0.2.40", "name": "x", "ports": "web"}, "ports")):
			with self.subTest(wrong), self.assertRaisesRegex(ValueError, said):
				network.edit_address(found, wrong)
		# Moved to another address: the old one is free again
		network.edit_address(found, {"ip": "10.10.10.101", "name": "mail"}, original="10.10.10.100")
		self.assertEqual([item["ip"] for item in found["addresses"]], ["10.10.10.101"])
		network.remove_address(found, "10.10.10.101")
		self.assertEqual(found["addresses"], [])

	def test_a_network_removed_takes_its_written_addresses_along(self):
		found = store()
		network.edit_address(found, {"ip": "10.10.10.100", "name": "mail"})
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old kikayo"})
		dmz = next(item for item in found["networks"] if item["name"] == "DMZ")
		network.remove_network(found, dmz["id"])
		self.assertEqual([item["ip"] for item in found["addresses"]], ["10.3.0.12"])

	def test_what_harbor_knows_outside_every_network_is_said(self):
		seen = network.overview(store(), network.known_servers({"far": {"host": "198.51.100.7"}}))
		self.assertEqual(seen["outside"], [{"ip": "198.51.100.7", "servers": [{"name": "far", "source": "servers"}], "forwarded_from": []}])

	def test_kept_and_exported(self):
		found = store()
		network.edit_address(found, {"ip": "192.0.2.37", "name": "Old | prod", "wan": "WAN3", "forward": "10.3.0.10", "ports": "80,443"})
		with tempfile.TemporaryDirectory() as folder:
			path = str(Path(folder) / "network.json")
			network.save(path, found)
			self.assertEqual(network.load(path), found)
			self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
		text = network.markdown(found, title="Network of example")
		self.assertIn("## VLAN3 · 10.3.0.0/24 · 255.255.255.0 · VLAN 3", text)
		# Public first, though its address sorts after the internal ones
		network.edit_network(found, {"name": "Public 2", "cidr": "198.51.100.0/28"})
		text = network.markdown(found, title="Network of example")
		self.assertEqual([line.split(" · ")[0] for line in text.splitlines() if line.startswith("## ")], ["## Public", "## Public 2", "## VLAN3", "## DMZ"])
		self.assertIn("| 192.0.2.37 | Old \\| prod | WAN3 | 10.3.0.10 | 80,443 |  |", text)



class GatewayTests(unittest.TestCase):
	"""A network with no gateway offers its first address as it; written in as used by the gateway, it is the network's
	gateway (Write in…, Save)"""

	def test_the_first_address_is_offered_and_written_in_as_the_gateway(self):
		found = store()
		public = next(item for item in network.overview(found)["networks"] if item["name"] == "Public")
		self.assertEqual(public["suggested_gateway"], "192.0.2.33")
		self.assertIn({"ip": "192.0.2.33", "role": "suggested"}, public["listed"])
		self.assertEqual(public["next_free"], "192.0.2.34")
		network.edit_address(found, {"ip": "192.0.2.33", "name": "Gateway"})
		self.assertEqual(found["networks"][0]["gateway"], "192.0.2.33")
		self.assertEqual(found["addresses"], [])
		public = next(item for item in network.overview(found)["networks"] if item["name"] == "Public")
		self.assertEqual((public["suggested_gateway"], public["used"][0]["role"]), ("", "gateway"))
		# VLAN3 has its gateway: nothing offered
		vlan3 = next(item for item in network.overview(found)["networks"] if item["name"] == "VLAN3")
		self.assertEqual(vlan3["suggested_gateway"], "")

	def test_a_gateway_written_in_before_becomes_the_networks(self):
		found = store()
		network.edit_address(found, {"ip": "192.0.2.33", "name": "Router", "note": "In the rack"})
		network.edit_address(found, {"ip": "192.0.2.33", "name": "Gateway", "note": "In the rack"}, original="192.0.2.33")
		self.assertEqual(found["networks"][0]["gateway"], "192.0.2.33")
		self.assertEqual([item["note"] for item in found["addresses"]], ["In the rack"])


class GatewayRowTests(unittest.TestCase):
	"""The gateway set (Write in…, Save on the one offered) is said as the network and broadcast addresses are, without a
	button: it kept Write in…, which opened with its name gone"""

	def rows(self, items, forwards=False):
		import json
		import re
		import subprocess
		source = (ROOT / "admin/static/app.js").read_text()
		lift = lambda name: re.search(r"\n(function " + name + r"\(.*?\n\}\n)", source, re.S).group(1)
		harness = """
const el = (tag, props = {}, ...children) => ({ tag, ...props, children });
const svgIcon = (name) => ({ tag: "svg", name });
const tonedButton = (label) => ({ tag: "button", label, className: "button" });
const askNetworkAddress = () => {};
const networkSpan = (first, last) => !last || last === first ? first : `${first}–${last}`;
const networkData = { networks: [{ name: "DMZ", cidr: "10.10.10.0/24" }, { name: "Public", cidr: "192.0.2.32/28" }] };
const ipNumber = (ip) => ip.split(".").reduce((sum, part) => sum * 256 + Number(part), 0);
""" + lift("networkNameOf") + lift("networkUsedBy") + lift("networkForwards") + lift("networkRow") + f"""
for (const item of {json.dumps(items)}) {{
	const row = networkRow({{ name: "Public" }}, item);
	const last = row.children[row.children.length - 1];
	console.log(JSON.stringify([row.className, last.tag === "button" ? last.label || last.children.filter((part) => typeof part === "string").join("") : "", row.children[{2 if forwards else 1}].children.map((part) => part.textContent || part.children?.slice(1).map((bit) => typeof bit === "string" ? bit : bit.textContent).join(" ") || "").join(" ")]));
}}"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return [json.loads(line) for line in result.stdout.splitlines()]

	def test_the_gateway_set_has_no_button(self):
		gateway, offered, written = self.rows([
			{"ip": "192.0.2.33", "role": "gateway", "servers": [], "written": None},
			{"ip": "192.0.2.33", "role": "suggested"},
			{"ip": "192.0.2.33", "role": "gateway", "servers": [], "written": {"ip": "192.0.2.33", "name": "Router", "note": ""}}])
		# A free line has Add, its first address written in (Add address… under the card is gone)
		free, = self.rows([{"ip": "192.0.2.34", "last": "192.0.2.36", "free": True, "count": 3}])
		self.assertEqual(free, ["network-row free", "Add", "Free · 3"])
		# Forwarded to from a public address: kept there, no Write in… here
		forwarded, = self.rows([{"ip": "10.10.10.100", "role": "", "servers": [], "written": None, "forwarded_from": [{"ip": "192.0.2.46", "name": "Mail", "wan": "", "ports": ""}]}])
		self.assertEqual(forwarded, ["network-row", "", "Mail"])
		# The address forwarded to said with its network (it was said without)
		public, = self.rows([{"ip": "192.0.2.46", "role": "", "servers": [], "written": {"ip": "192.0.2.46", "name": "Mail", "note": "", "forward": "10.10.10.100", "wan": "", "ports": ""}}], forwards=True)
		self.assertEqual(public[2], "10.10.10.100 DMZ")
		self.assertEqual(gateway, ["network-row free", "", "Gateway"])
		self.assertEqual(offered, ["network-row free", "Write in…", "Gateway?"])
		self.assertEqual(written[1], "Edit…")


class ReservedRangeTests(unittest.TestCase):
	"""A range set aside in a network (DHCP's: 10.3.0.100-199): one line, not free, not offered; an address in it that
	is used said as used"""

	def test_a_range_is_set_aside(self):
		found = store()
		self.assertEqual(network.edit_address(found, {"ip": "10.3.0.100 - 199", "name": "DHCP", "note": "On the firewall"}), "10.3.0.100-10.3.0.199")
		self.assertEqual(found["addresses"][0], {"ip": "10.3.0.100", "last": "10.3.0.199", "name": "DHCP", "note": "On the firewall"})
		vlan3 = next(item for item in network.overview(found, network.known_servers({"test-01": {"host": "10.3.0.150"}}))["networks"] if item["name"] == "VLAN3")
		self.assertEqual((vlan3["reserved_count"], vlan3["used_count"], vlan3["free_count"]), (99, 2, 153))
		self.assertEqual(vlan3["reserved"][0]["count"], 100)
		self.assertEqual(vlan3["free_ranges"], [("10.3.0.2", "10.3.0.99"), ("10.3.0.200", "10.3.0.254")])
		self.assertIn("| 10.3.0.100-10.3.0.199 | DHCP (set aside) |", network.markdown(found))
		# In a small network: one line in its place
		network.edit_address(found, {"ip": "192.0.2.40-192.0.2.44", "name": "Spare"})
		public = next(item for item in network.overview(found)["networks"] if item["name"] == "Public")
		listed = [(item["ip"], item.get("role") or ("free" if item.get("free") else "")) for item in public["listed"]]
		self.assertIn(("192.0.2.40", "reserved"), listed)
		self.assertNotIn(("192.0.2.41", "free"), listed)
		self.assertEqual((public["free_count"], public["reserved_count"]), (9, 5))

	def test_a_range_is_changed_and_kept_apart(self):
		found = store()
		network.edit_address(found, {"ip": "10.3.0.100-199", "name": "DHCP"})
		for wrong in ({"ip": "10.3.0.150-220", "name": "Other"}, {"ip": "10.3.0.200-10.3.0.100", "name": "Back"},
					  {"ip": "10.3.0.250-10.3.1.5", "name": "Out"}, {"ip": "10.3.0.250-255", "name": "Broadcast"},
					  {"ip": "10.3.0.210-220", "name": "Ports", "ports": "80"}):
			with self.assertRaises(ValueError):
				network.edit_address(found, wrong)
		network.edit_address(found, {"ip": "10.3.0.100-149", "name": "DHCP"}, original="10.3.0.100")
		self.assertEqual([(item["ip"], item["last"]) for item in found["addresses"]], [("10.3.0.100", "10.3.0.149")])
		network.remove_address(found, "10.3.0.100")
		self.assertEqual(found["addresses"], [])


class ForwardedTests(unittest.TestCase):
	"""An internal address a public one forwards to is used, by that one's name, though nothing is written in on it
	(Mail on 192.0.2.46 forwarding to 10.10.10.100 left it free in the DMZ)"""

	def test_the_address_forwarded_to_is_used(self):
		found = store()
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "wan": "WAN12", "forward": "10.10.10.100", "ports": "25,443"})
		dmz = next(item for item in network.overview(found)["networks"] if item["name"] == "DMZ")
		self.assertEqual([item["ip"] for item in dmz["used"]], ["10.10.10.100"])
		self.assertEqual(dmz["used"][0]["forwarded_from"][0]["name"], "Mail")
		self.assertEqual(dmz["free_count"], 253)
		self.assertIn("| 10.10.10.100 | Mail |", network.markdown(found))
		# Kept on the public address: not written in here
		with self.assertRaisesRegex(ValueError, "kept on 192.0.2.46"):
			network.edit_address(found, {"ip": "10.10.10.100", "name": "Mail again"})

	def test_an_address_forwarded_to_in_no_network_is_said(self):
		# Its network removed (before that was refused): the address still forwarded to is said, its network offered
		found = store()
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "forward": "172.16.5.100"})
		outside = network.overview(found)["outside"]
		self.assertEqual(outside, [{"ip": "172.16.5.100", "servers": [], "forwarded_from": [{"ip": "192.0.2.46", "name": "Mail", "wan": "", "ports": ""}]}])

	def test_a_network_pointed_into_stays(self):
		found = store()
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "forward": "10.10.10.100"})
		dmz = next(item for item in found["networks"] if item["name"] == "DMZ")
		self.assertEqual(next(item for item in network.overview(found)["networks"] if item["name"] == "DMZ")["forwarded_into"], ["192.0.2.46"])
		with self.assertRaisesRegex(ValueError, "192.0.2.46 \\(Mail\\) forwards into it"):
			network.remove_network(found, dmz["id"])
		# Nor changed so the address falls out of it; changed so it stays in, it may be
		with self.assertRaisesRegex(ValueError, "leave out"):
			network.edit_network(found, {"name": "DMZ", "cidr": "10.10.10.0/26"}, dmz["id"])
		network.edit_network(found, {"name": "DMZ", "cidr": "10.10.10.0/25", "vlan": 10}, dmz["id"])
		# Pointed elsewhere, it can go
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail"}, original="192.0.2.46")
		network.remove_network(found, dmz["id"])
		self.assertNotIn("DMZ", [item["name"] for item in found["networks"]])


class NetworkApiTests(unittest.TestCase):
	"""The routes, as Settings, Network calls them: on a member nothing is changed (its master keeps its network)"""

	def setUp(self):
		import ast
		import socket
		import threading
		from flask import Flask, abort, jsonify, request
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.path = str(Path(folder.name) / "network.json")
		self.audited, self.member = [], None
		app = Flask("network")
		names = ("network_answer", "api_network", "api_network_networks", "api_network_addresses", "api_network_export")
		nodes = [node for node in ast.parse((ROOT / "admin/app.py").read_text()).body if isinstance(node, ast.FunctionDef) and node.name in names]
		self.assertEqual(len(nodes), len(names))
		namespace = {"app": app, "require_admin": lambda: None, "member_of": lambda: self.member, "request": request, "jsonify": jsonify,
					 "error": lambda message, status=400, field=None: (jsonify(error=message, field=field), status), "audit": self.audited.append,
					 "_network": network, "NETWORK": self.path, "NETWORK_LOCK": threading.Lock(), "socket": socket, "abort": abort,
					 "network_known": lambda: network.known_servers({"test-01": {"host": "10.3.0.19"}})}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "network", "exec"), namespace)
		self.client = app.test_client()

	def test_networks_and_addresses_through_the_routes(self):
		answer = self.client.post("/api/network/networks", json={"name": "VLAN3", "cidr": "10.3.0.0/24", "vlan": 3}).json
		self.assertEqual(answer["networks"][0]["used"][0]["servers"][0]["name"], "test-01")
		self.assertEqual(self.audited, ["Added the network VLAN3 (10.3.0.0/24, VLAN 3)"])
		identifier = answer["networks"][0]["id"]
		self.client.put("/api/network/networks", json={"id": identifier, "name": "VLAN3", "cidr": "10.3.0.0/24", "vlan": 3, "gateway": "10.3.0.1"})
		answer = self.client.post("/api/network/addresses", json={"ip": "10.3.0.12", "name": "Old kikayo"}).json
		self.assertEqual(answer["networks"][0]["next_free"], "10.3.0.2")
		wrong = self.client.post("/api/network/addresses", json={"ip": "10.3.0.12", "name": "Again"})
		self.assertEqual(wrong.status_code, 400)
		self.assertIn("already", wrong.json["error"])
		self.client.put("/api/network/addresses", json={"original": "10.3.0.12", "ip": "10.3.0.13", "name": "Old kikayo"})
		self.assertEqual(network.load(self.path)["addresses"][0]["ip"], "10.3.0.13")
		exported = self.client.get("/api/network/export").json
		self.assertTrue(exported["name"].startswith("network-") and exported["name"].endswith(".md"))
		self.assertIn("| 10.3.0.13 | Old kikayo |", exported["text"])
		self.client.delete("/api/network/addresses", json={"ip": "10.3.0.13"})
		self.client.delete("/api/network/networks", json={"id": identifier})
		self.assertEqual(network.load(self.path), {"networks": [], "addresses": []})

	def test_a_member_changes_nothing(self):
		self.member = {"name": "Harbor Master", "address": "https://master.example.com"}
		self.assertEqual(self.client.post("/api/network/networks", json={"name": "LAN", "cidr": "10.3.0.0/24"}).status_code, 409)
		self.assertEqual(self.client.get("/api/network").json["member_of"], "Harbor Master")


class NetworkKnownTests(unittest.TestCase):
	"""This server is found at its public address also when none is set under Preferences: the one found, as the
	header's External says (a server behind NAT was not seen in its public network)"""

	def known(self, preferences):
		import ast
		import socket
		import sys
		import types
		node = next(node for node in ast.parse((ROOT / "admin/app.py").read_text()).body if isinstance(node, ast.FunctionDef) and node.name == "network_known")
		system = types.ModuleType("harbor.core.system")
		system.System = lambda: None
		kept = types.ModuleType("harbor.server.servers")
		kept.servers = lambda system: {}
		server = types.ModuleType("harbor.server")
		server.servers = kept
		modules = {"harbor": types.ModuleType("harbor"), "harbor.core": types.ModuleType("harbor.core"), "harbor.core.system": system,
				   "harbor.server": server, "harbor.server.servers": kept}
		namespace = {"cfg": preferences, "_network": network, "socket": socket, "server_addresses": lambda: ["10.3.0.17"],
					 "detected_public_address": lambda: "192.0.2.42"}
		exec(compile(ast.Module(body=[node], type_ignores=[]), "network", "exec"), namespace)
		saved = {name: sys.modules.get(name) for name in modules}
		sys.modules.update(modules)
		try:
			return namespace["network_known"]()
		finally:
			for name, module in saved.items():
				if module is None:
					sys.modules.pop(name, None)
				else:
					sys.modules[name] = module

	def test_the_public_address_found_is_this_server(self):
		found = self.known({})
		self.assertEqual(found["192.0.2.42"][0]["source"], "this")
		self.assertEqual(found["10.3.0.17"][0]["source"], "this")

	def test_the_public_address_set_wins(self):
		found = self.known({"public_address": "198.51.100.9"})
		self.assertIn("198.51.100.9", found)
		self.assertNotIn("192.0.2.42", found)


if __name__ == "__main__":
	unittest.main()
