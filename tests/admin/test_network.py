"""Settings, Network: the networks with their names and VLANs, what each address is used by, and what is free
(lib/network.py, 1.0.238)"""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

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
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old web"})
		network.edit_address(found, {"ip": "192.0.2.37", "name": "Old prod", "forward": "10.3.0.10", "ports": "80, 443"})
		known = network.known_servers({"test-01": {"host": "10.3.0.19", "public": "192.0.2.44"}, "old": {"kind": "windows", "share": "//10.3.0.10/d$/web"}},
									  own_name="harbor", own_addresses=["10.3.0.5"])
		seen = network.overview(found, known)
		vlan3 = next(item for item in seen["networks"] if item["name"] == "VLAN3")
		used = {item["ip"]: item for item in vlan3["used"]}
		self.assertEqual(sorted(used), ["10.3.0.1", "10.3.0.10", "10.3.0.12", "10.3.0.19", "10.3.0.5"])
		self.assertEqual(used["10.3.0.1"]["role"], "gateway")
		self.assertEqual(used["10.3.0.19"]["servers"][0]["name"], "test-01")
		self.assertEqual(used["10.3.0.10"]["forwarded_from"], [{"ip": "192.0.2.37", "name": "Old prod", "ports": "80,443", "note": ""}])
		self.assertEqual(vlan3["next_free"], "10.3.0.2", "the first free one is offered")
		self.assertEqual(vlan3["free_ranges"][:2], [("10.3.0.2", "10.3.0.4"), ("10.3.0.6", "10.3.0.9")])
		self.assertEqual((vlan3["used_count"], vlan3["free_count"]), (4, 249), "the gateway is neither")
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
							({"ip": "10.10.10.7", "name": ""}, "used by"), ({"ip": "10.10.10.7", "name": "x", "forward": "10.3.0.9"}, "Only a public"),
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
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old web"})
		dmz = next(item for item in found["networks"] if item["name"] == "DMZ")
		network.remove_network(found, dmz["id"])
		self.assertEqual([item["ip"] for item in found["addresses"]], ["10.3.0.12"])

	def test_what_harbor_knows_outside_every_network_is_said(self):
		seen = network.overview(store(), network.known_servers({"far": {"host": "198.51.100.7"}}))
		self.assertEqual(seen["outside"], [{"ip": "198.51.100.7", "servers": [{"name": "far", "source": "servers"}], "forwarded_from": []}])

	def test_kept_and_exported(self):
		found = store()
		network.edit_address(found, {"ip": "192.0.2.37", "name": "Old | prod", "forward": "10.3.0.10", "ports": "80,443"})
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
		self.assertIn("| 192.0.2.37 | Old \\| prod | 10.3.0.10 | 80,443 |  |", text)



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
const el = (tag, props = {}, ...children) => ({ tag, ...props, children, style: { setProperty() {} } });
const networkTone = () => "";
const svgIcon = (name) => ({ tag: "svg", name });
const toneServer = (node, name) => Object.assign(node, { tone: name });
const tonedButton = (label) => ({ tag: "button", label, className: "button" });
const askNetworkAddress = () => {};
const networkSpan = (first, last) => !last || last === first ? first : `${first}–${last}`;
const networkData = { networks: [{ name: "DMZ", cidr: "10.10.10.0/24" }, { name: "Public", cidr: "192.0.2.32/28" }] };
const ipNumber = (ip) => ip.split(".").reduce((sum, part) => sum * 256 + Number(part), 0);
""" + lift("networkNameOf") + lift("networkUsedBy") + lift("networkForwards") + lift("networkForwardsNet") + lift("portTag") + "const PORT_KINDS = {};\n" + lift("networkRow") + f"""
for (const item of {json.dumps(items)}) {{
	const row = networkRow({{ name: "Public" }}, item);
	const actions = row.children[row.children.length - 1].children;
	const last = actions[actions.length - 1] || {{}};
	console.log(JSON.stringify([row.className, last.tag === "button" ? last.label || (last.children || []).filter((part) => typeof part === "string").join("") || last.title : "", row.children[{2 if forwards else 1}].children.map((part) => part.textContent || part.children?.slice(1).map((bit) => typeof bit === "string" ? bit : bit.textContent).join(" ") || "").join(" "), row.children[3].children.map((part) => part.textContent).join(" ")]));
}}"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return [json.loads(line) for line in result.stdout.splitlines()]

	def test_the_gateway_set_has_no_button(self):
		gateway, offered, written = self.rows([
			{"ip": "192.0.2.33", "role": "gateway", "servers": [], "written": None},
			{"ip": "192.0.2.33", "role": "suggested"},
			{"ip": "192.0.2.33", "role": "gateway", "servers": [], "written": {"ip": "192.0.2.33", "name": "Router", "note": ""}}])
		# Forwarded to from a public address: kept there, no Write in… here
		forwarded, = self.rows([{"ip": "10.10.10.100", "role": "", "servers": [], "written": None, "forwarded_from": [{"ip": "192.0.2.46", "name": "Mail", "ports": "", "note": ""}]}])
		self.assertEqual(forwarded, ["network-row", "", "Mail", "Public"])
		# An internal address nothing forwards to says so where it would forward; a public one, or the gateway, does not
		internal, public_only, gateway_inside = self.rows([
			{"ip": "10.10.10.22", "role": "", "servers": [], "public": False, "written": {"ip": "10.10.10.22", "name": "sql-02", "note": ""}},
			{"ip": "192.0.2.40", "role": "", "servers": [], "public": True, "written": {"ip": "192.0.2.40", "name": "Spare", "note": ""}},
			{"ip": "10.10.10.1", "role": "gateway", "servers": [], "public": False, "written": {"ip": "10.10.10.1", "name": "Router", "note": ""}}], forwards=True)
		self.assertEqual((internal[2], public_only[2], gateway_inside[2]), ("Internal only", "", ""))
		# The address forwarded to, its network in a column of its own beside it (it was said without, then after it)
		public, = self.rows([{"ip": "192.0.2.46", "role": "", "servers": [], "written": {"ip": "192.0.2.46", "name": "Mail", "note": "", "forward": "10.10.10.100", "ports": ""}}], forwards=True)
		self.assertEqual(public[2:], ["10.10.10.100", "DMZ"])
		self.assertEqual(gateway, ["network-row free", "", "Gateway", ""])
		self.assertEqual(offered, ["network-row free", "Write in 192.0.2.33", "Gateway?", ""])
		self.assertEqual(written[1], "Edit 192.0.2.33")


class HostNameTests(unittest.TestCase):
	"""A server kept in Servers by its name (prod-01, kikayo) is found on its address, looked up: only one kept by its
	address (test-01) was, so the others had no icon or colour"""

	def test_a_host_kept_as_a_name_is_looked_up(self):
		names = {"prod-01": "10.3.0.20", "kikayo": "10.3.0.18"}
		known = network.known_servers({"prod-01": {"host": "prod-01"}, "kikayo": {"host": "kikayo"}, "gone": {"host": "gone"},
									   "test-01": {"host": "10.3.0.19"}, "old": {"kind": "windows", "share": "//old-prod/d$"}},
									  resolve=lambda host: names.get(host, {"old-prod": "10.3.0.10"}.get(host, "")))
		self.assertEqual({ip: [server["name"] for server in servers] for ip, servers in known.items()},
						 {"10.3.0.10": ["old"], "10.3.0.18": ["kikayo"], "10.3.0.19": ["test-01"], "10.3.0.20": ["prod-01"]})
		# Without a way to look it up, as before: only the addresses
		self.assertEqual(list(network.known_servers({"prod-01": {"host": "prod-01"}})), [])


class SeveralForwardsTests(unittest.TestCase):
	"""A public address written in once more for each thing it forwards, on its own ports (185.150.199.34: 80,443 to
	harbor, 8110 to a Proxmox node): it was refused as written in already"""

	def test_a_public_address_forwards_to_several(self):
		found = store()
		network.edit_network(found, {"name": "LAN", "cidr": "192.168.88.0/24"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "harbor", "forward": "10.3.0.5", "ports": "80,443"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "PVE01", "forward": "192.168.88.110", "ports": "8110"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "PVE02", "forward": "192.168.88.120", "ports": "8120-8121"})
		for wrong, said in (({"ip": "192.0.2.34", "name": "X", "forward": "192.168.88.130", "ports": "443"}, "port 80, 443 to 10.3.0.5"),
							({"ip": "192.0.2.34", "name": "X", "forward": "192.168.88.130", "ports": "8121"}, "8120-8121"),
							({"ip": "192.0.2.34", "name": "X", "forward": "192.168.88.130"}, "already"),
							({"ip": "192.0.2.34", "name": "X"}, "another forward")):
			with self.subTest(wrong), self.assertRaisesRegex(ValueError, said):
				network.edit_address(found, wrong)
		public = next(item for item in network.overview(found)["networks"] if item["name"] == "Public")
		self.assertEqual([(item["ip"], item["written"]["name"]) for item in public["used"]], [("192.0.2.34", "harbor"), ("192.0.2.34", "PVE01"), ("192.0.2.34", "PVE02")])
		self.assertEqual(public["used_count"], 1)
		self.assertEqual([item["written"]["name"] for item in public["listed"] if item.get("written")], ["harbor", "PVE01", "PVE02"])
		# Each changed and forgotten by what it forwards to
		network.edit_address(found, {"ip": "192.0.2.34", "name": "PVE01", "forward": "192.168.88.110", "ports": "8111", "original_forward": "192.168.88.110"}, original="192.0.2.34")
		self.assertEqual(next(item for item in found["addresses"] if item.get("forward") == "192.168.88.110")["ports"], "8111")
		network.remove_address(found, "192.0.2.34", "192.168.88.120")
		self.assertEqual(sorted(item["name"] for item in found["addresses"]), ["PVE01", "harbor"])

	def test_two_forwards_to_the_same_address_are_told_apart_by_their_ports(self):
		# pve03 written in to .120 by mistake (pve02's), on its own port, then changed to .130: it was taken for pve02
		# and refused as its own port
		found = store()
		network.edit_network(found, {"name": "LAN", "cidr": "192.168.88.0/24"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "pve02", "forward": "192.168.88.120", "ports": "8120"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "pve03", "forward": "192.168.88.120", "ports": "8130"})
		network.edit_address(found, {"ip": "192.0.2.34", "name": "pve03", "forward": "192.168.88.130", "ports": "8130",
									 "original_forward": "192.168.88.120", "original_ports": "8130"}, original="192.0.2.34")
		self.assertEqual(sorted((item["name"], item["forward"], item["ports"]) for item in found["addresses"]),
						 [("pve02", "192.168.88.120", "8120"), ("pve03", "192.168.88.130", "8130")])
		network.remove_address(found, "192.0.2.34", "192.168.88.120", "8120")
		self.assertEqual([item["name"] for item in found["addresses"]], ["pve03"])


class FoundNameTests(unittest.TestCase):
	"""What an address is used by need not be typed where Harbor finds it: a server it knows on the address, or on the
	internal address a public one forwards to (each was typed by hand, though Harbor knew them)"""

	def setUp(self):
		self.found = store()
		self.known = network.known_servers({"linux-02": {"host": "10.3.0.16"}})

	def test_a_known_address_or_one_forwarding_to_it_needs_no_name(self):
		network.edit_address(self.found, {"ip": "10.3.0.16", "note": "Ubuntu - Harbor"}, known=self.known)
		network.edit_address(self.found, {"ip": "192.0.2.41", "forward": "10.3.0.16", "ports": "80,443"}, known=self.known)
		public = next(item for item in network.overview(self.found, self.known)["networks"] if item["name"] == "Public")
		self.assertEqual([server["name"] for server in public["used"][0]["forward_servers"]], ["linux-02"])
		self.assertIn("| 192.0.2.41 | linux-02 | 10.3.0.16 |", network.markdown(self.found, self.known))
		# Nothing Harbor knows, and a range: a name is still needed
		for data in ({"ip": "10.3.0.40"}, {"ip": "192.0.2.42", "forward": "10.3.0.40"}, {"ip": "10.3.0.100-199"}):
			with self.subTest(data), self.assertRaisesRegex(ValueError, "used by"):
				network.edit_address(self.found, data, known=self.known)

	def test_the_name_is_taken_from_what_it_forwards_to(self):
		import json
		import re
		import subprocess
		source = (ROOT / "admin/static/app.js").read_text()
		lift = lambda name: re.search(r"\n(function " + name + r"\(.*?\n\}\n)", source, re.S).group(1)
		item = {"ip": "192.0.2.41", "role": "", "servers": [], "written": {"ip": "192.0.2.41", "name": "", "forward": "10.3.0.16"},
				"forward_servers": [{"name": "linux-02", "source": "servers"}]}
		harness = """const el = (tag, props = {}, ...children) => ({ tag, ...props, children, textContent: props.textContent ?? children.filter((part) => typeof part === "string").join("") });
const svgIcon = (name) => ({ tag: "svg", name });
const toneServer = (node, name) => Object.assign(node, { tone: name });
""" + lift("networkUsedBy") + f"console.log(JSON.stringify(networkUsedBy({json.dumps(item)}).map((part) => [part.textContent, part.children[0].children[0]?.name || ''])))"
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["linux-02", "server"]])

	def test_a_name_written_as_a_server_s_host_is_that_server(self):
		"""185.150.199.46 said mailserver.vns.dk and mail: written in by the host of the server Servers calls mail"""
		import json
		import re
		import subprocess
		known = network.known_servers({"mail": {"host": "mailserver.example.com", "public": "192.0.2.46"}})
		self.assertEqual(known["192.0.2.46"][0]["host"], "mailserver.example.com")
		source = (ROOT / "admin/static/app.js").read_text()
		lift = lambda name: re.search(r"\n(function " + name + r"\(.*?\n\}\n)", source, re.S).group(1)
		item = {"ip": "192.0.2.46", "role": "", "servers": known["192.0.2.46"], "written": {"ip": "192.0.2.46", "name": "MailServer.example.com", "forward": "10.0.0.100"}}
		harness = """const el = (tag, props = {}, ...children) => ({ tag, ...props, children, textContent: props.textContent ?? children.filter((part) => typeof part === "string").join("") });
const svgIcon = (name) => ({ tag: "svg", name });
const toneServer = (node, name) => Object.assign(node, { tone: name });
""" + lift("networkUsedBy") + f"console.log(JSON.stringify(networkUsedBy({json.dumps(item)}).map((part) => [part.textContent, part.tone || '', part.title])))"
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["MailServer.example.com", "mail", "In Servers as mail"]])

	def test_a_name_servers_does_not_have_is_grey(self):
		"""Every name written in coloured made a rainbow on linux-01, two alike: only a server Harbor knows is coloured"""
		import json
		import re
		import subprocess
		source = (ROOT / "admin/static/app.js").read_text()
		lift = lambda name: re.search(r"\n(function " + name + r"\(.*?\n\}\n)", source, re.S).group(1)
		item = {"ip": "192.0.2.37", "role": "", "servers": [], "written": {"ip": "192.0.2.37", "name": "old-prod-01", "forward": "10.0.0.10"}}
		harness = """const el = (tag, props = {}, ...children) => ({ tag, ...props, children, textContent: props.textContent ?? children.filter((part) => typeof part === "string").join("") });
const svgIcon = (name) => ({ tag: "svg", name });
const toneServer = (node, name) => Object.assign(node, { tone: name });
""" + lift("networkUsedBy") + f"console.log(JSON.stringify(networkUsedBy({json.dumps(item)}).map((part) => [part.textContent, part.tone || ''])))"
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["old-prod-01", ""]])



class PortTagTests(unittest.TestCase):
	"""Each port a tag in the colour of its kind, what it is said under the pointer, so an open port is seen at a glance"""

	def test_a_port_is_tagged_by_its_kind(self):
		import json
		import re
		import subprocess
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("const PORT_KINDS = {")
		harness = "const el = (tag, props = {}) => ({ tag, ...props });\n" + source[start:source.index("\n};\n", start) + 4] \
			+ re.search(r"\n(function portTag\(.*?\n\}\n)", source, re.S).group(1) \
			+ "console.log(JSON.stringify(['443', '993', '22', '3389', '1433', '8000-8100'].map((port) => [portTag(port).className, portTag(port).title])))"
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["dns-chip port-web", "HTTPS (443)"], ["dns-chip port-mail", "IMAPS (993)"],
			["dns-chip port-shell", "SSH (22)"], ["dns-chip port-remote", "Remote Desktop (3389)"],
			["dns-chip port-data", "Microsoft SQL Server (1433)"], ["dns-chip", "Port 8000-8100"]])


class NetworkStateTests(unittest.TestCase):
	def test_none_free_is_red_and_few_free_amber(self):
		"""1 used, 0 free was amber, the colour of few left (1.6.65)"""
		import subprocess
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("const networkState = ")
		lifted = source[start:source.index("\n", start) + 1]
		for used, free, colour in ((1, 0, "bad"), (253, 0, "bad"), (13, 1, "warn"), (228, 25, "warn"), (4, 9, "ok"), (4, 249, "ok")):
			result = subprocess.run(["node", "-e", lifted + f"console.log(networkState({{ used_count: {used}, free_count: {free} }}))"], capture_output=True, text=True)
			self.assertEqual(result.stdout.strip(), colour, f"{used} used, {free} free {result.stderr}")
		self.assertIn("stateClass: networkState(network)", source)


class ListedTests(unittest.TestCase):
	"""A network's table lists only what is used and set aside: no free lines, and the network address, the broadcast and
	a gateway nothing is known of are said in its head (they took three lines of every network)"""

	def test_only_the_used_addresses_are_listed(self):
		import json
		import re
		import subprocess
		found = store()
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old web"})
		network.edit_address(found, {"ip": "10.3.0.100 - 199", "name": "DHCP"})
		vlan3 = next(item for item in network.overview(found)["networks"] if item["name"] == "VLAN3")
		source = (ROOT / "admin/static/app.js").read_text()
		lifted = re.search(r"\n(const networkListed = .*?\n)(?=function )", source, re.S).group(1)
		result = subprocess.run(["node", "-e", lifted + f"console.log(JSON.stringify(networkListed({json.dumps(vlan3)}).map((item) => item.ip)))"], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), ["10.3.0.12", "10.3.0.100"])
		self.assertEqual(vlan3["next_free"], "10.3.0.2")

	def test_an_address_two_forwards_come_to_has_a_line_each(self):
		"""Plex and Sabnzbd on one machine stood side by side on one line inside, while the public address had a line each"""
		import json
		import re
		import subprocess
		found = store()
		network.edit_address(found, {"ip": "192.0.2.40", "name": "Plex", "forward": "10.3.0.50", "ports": "32400"})
		network.edit_address(found, {"ip": "192.0.2.40", "name": "Sabnzbd", "forward": "10.3.0.50", "ports": "8080"})
		vlan3 = next(item for item in network.overview(found)["networks"] if item["name"] == "VLAN3")
		source = (ROOT / "admin/static/app.js").read_text()
		lifted = re.search(r"\n(const networkListed = .*?\n)(?=function )", source, re.S).group(1)
		shown = "networkListed(%s).map((item) => [item.ip, item.forwarded_from.map((from) => from.name)])" % json.dumps(vlan3)
		result = subprocess.run(["node", "-e", lifted + f"console.log(JSON.stringify({shown}))"], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(sorted(json.loads(result.stdout)), [["10.3.0.50", ["Plex"]], ["10.3.0.50", ["Sabnzbd"]]])


class ReservedRangeTests(unittest.TestCase):
	"""A range set aside in a network (DHCP's: 10.3.0.100-199): one line, not free, not offered; an address in it that
	is used said as used"""

	def test_a_range_is_set_aside(self):
		found = store()
		self.assertEqual(network.edit_address(found, {"ip": "10.3.0.100 - 199", "name": "DHCP", "note": "On the firewall"}), "10.3.0.100-10.3.0.199")
		self.assertEqual(found["addresses"][0], {"ip": "10.3.0.100", "last": "10.3.0.199", "name": "DHCP", "note": "On the firewall"})
		vlan3 = next(item for item in network.overview(found, network.known_servers({"test-01": {"host": "10.3.0.150"}}))["networks"] if item["name"] == "VLAN3")
		# The gateway (10.3.0.1) is neither used nor free: every network has one (it was counted as used)
		self.assertEqual((vlan3["reserved_count"], vlan3["used_count"], vlan3["free_count"]), (99, 1, 153))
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
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "forward": "10.10.10.100", "ports": "25,443"})
		dmz = next(item for item in network.overview(found)["networks"] if item["name"] == "DMZ")
		self.assertEqual([item["ip"] for item in dmz["used"]], ["10.10.10.100"])
		self.assertEqual(dmz["used"][0]["forwarded_from"][0]["name"], "Mail")
		self.assertEqual(dmz["free_count"], 253)
		self.assertIn("| 10.10.10.100 | Mail |", network.markdown(found))
		# Its note too, as its name and ports (it was left out)
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "forward": "10.10.10.100", "ports": "25,443", "note": "mailcow"}, original="192.0.2.46")
		dmz = next(item for item in network.overview(found)["networks"] if item["name"] == "DMZ")
		self.assertEqual(dmz["used"][0]["forwarded_from"][0]["note"], "mailcow")
		self.assertIn("| 10.10.10.100 | Mail |  |  | mailcow |", network.markdown(found))
		# Kept on the public address: not written in here
		with self.assertRaisesRegex(ValueError, "kept on 192.0.2.46"):
			network.edit_address(found, {"ip": "10.10.10.100", "name": "Mail again"})

	def test_a_server_that_only_goes_out_through_a_public_address_is_not_on_it(self):
		# sql-02 behind NAT is seen from outside at the public address that forwards to harbor: it answers nothing there
		found = store()
		network.edit_address(found, {"ip": "192.0.2.34", "name": "harbor", "forward": "10.3.0.5", "ports": "80,443"})
		known = network.known_servers({"sql-02": {"host": "10.3.0.22", "public": "192.0.2.34"}}, "harbor", ["10.3.0.5"], "192.0.2.34")
		public = next(item for item in network.overview(found, known)["networks"] if item["name"] == "Public")
		self.assertEqual([server["name"] for server in public["used"][0]["servers"]], ["harbor"])
		self.assertIn("| 192.0.2.34 | harbor |", network.markdown(found, known))
		# Nothing forwarded: who is found on it stays said
		network.edit_address(found, {"ip": "192.0.2.34", "name": "harbor"}, original="192.0.2.34")
		public = next(item for item in network.overview(found, known)["networks"] if item["name"] == "Public")
		self.assertEqual([server["name"] for server in public["used"][0]["servers"]], ["harbor", "sql-02"])

	def test_an_address_forwarded_to_in_no_network_is_said(self):
		# Its network removed (before that was refused): the address still forwarded to is said, its network offered
		found = store()
		network.edit_address(found, {"ip": "192.0.2.46", "name": "Mail", "forward": "172.16.5.100"})
		outside = network.overview(found)["outside"]
		self.assertEqual(outside, [{"ip": "172.16.5.100", "servers": [], "forwarded_from": [{"ip": "192.0.2.46", "name": "Mail", "ports": "", "note": ""}]}])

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
		answer = self.client.post("/api/network/addresses", json={"ip": "10.3.0.12", "name": "Old web"}).json
		self.assertEqual(answer["networks"][0]["next_free"], "10.3.0.2")
		wrong = self.client.post("/api/network/addresses", json={"ip": "10.3.0.12", "name": "Again"})
		self.assertEqual(wrong.status_code, 400)
		self.assertIn("already", wrong.json["error"])
		self.client.put("/api/network/addresses", json={"original": "10.3.0.12", "ip": "10.3.0.13", "name": "Old web"})
		self.assertEqual(network.load(self.path)["addresses"][0]["ip"], "10.3.0.13")
		exported = self.client.get("/api/network/export").json
		self.assertTrue(exported["name"].startswith("network-") and exported["name"].endswith(".md"))
		self.assertIn("| 10.3.0.13 | Old web |", exported["text"])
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
					 "detected_public_address": lambda: "192.0.2.42", "host_address": lambda host: ""}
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


class NewVmAddressTests(unittest.TestCase):
	"""New VM's address as it is typed: its network's VLAN and gateway, and whether something uses it already"""

	def test_its_network_and_what_uses_it(self):
		found = store()
		network.edit_address(found, {"ip": "10.3.0.12", "name": "Old web"})
		network.edit_address(found, {"ip": "10.3.0.100-10.3.0.150", "name": "DHCP"})
		known = {"10.3.0.20": [{"name": "web-01", "source": "servers"}]}
		free = network.address_use(found, "10.3.0.21", known)
		self.assertEqual(free["network"], {"name": "VLAN3", "cidr": "10.3.0.0/24", "vlan": 3, "gateway": "10.3.0.1", "next_free": "10.3.0.2"})
		self.assertEqual(free["used_by"], "")
		self.assertEqual(network.address_use(found, "10.3.0.20", known)["used_by"], "web-01")
		self.assertEqual(network.address_use(found, "10.3.0.12", known)["used_by"], "Old web")
		self.assertEqual(network.address_use(found, "10.3.0.1", known)["used_by"], "the gateway")
		self.assertEqual(network.address_use(found, "10.3.0.120", known)["used_by"], "set aside (DHCP)")
		# In none of the networks kept: nothing said of it here
		self.assertEqual(network.address_use(found, "172.16.0.5", known), {"network": None, "used_by": ""})
		with self.assertRaises(ValueError):
			network.address_use(found, "nonsense")

	def test_something_answers_at_it(self):
		quiet = mock.Mock(returncode=1)
		with mock.patch.object(network.subprocess, "run", return_value=mock.Mock(returncode=0)):
			self.assertTrue(network.answers("192.0.2.15"))
		# No ping back, but a port refuses: a machine is there
		with mock.patch.object(network.subprocess, "run", return_value=quiet), \
				mock.patch.object(network.socket, "create_connection", side_effect=ConnectionRefusedError()):
			self.assertTrue(network.answers("192.0.2.15"))
		with mock.patch.object(network.subprocess, "run", return_value=quiet), \
				mock.patch.object(network.socket, "create_connection", side_effect=TimeoutError()):
			self.assertFalse(network.answers("192.0.2.15"))


if __name__ == "__main__":
	unittest.main()


class PrivateNetworkTests(unittest.TestCase):
	"""ZeroTier's and NetBird's networks on the page (1.6.66)"""

	def member(self, name, address):
		return {"name": name, "address": address}

	def test_a_network_in_an_account_is_shown_and_its_addresses_are_not_outside(self):
		private = [{"id": "a", "name": "Office", "cidr": "10.60.0.0/24", "kind": "ZeroTier", "where": "", "members": [self.member("Laptop", "10.60.0.7")]}]
		known = {"10.60.0.4": [{"name": "web", "source": "servers"}], "10.99.0.4": [{"name": "shop", "source": "servers"}]}
		answer = network.with_private(store(), known, private)
		self.assertEqual([item["name"] for item in answer["private"]], ["Office"])
		self.assertEqual([item["ip"] for item in answer["outside"]], ["10.99.0.4"])

	def test_one_written_in_as_a_network_is_that_one(self):
		private = [{"id": "a", "name": "Office", "cidr": "10.10.10.0/24", "kind": "ZeroTier", "where": "", "members": [self.member("Laptop", "10.10.10.7"), self.member("Phone", "")]}]
		known = {}
		answer = network.with_private(store(), known, private)
		self.assertEqual((answer["private"], known), ([], {}))
		dmz = next(item for item in answer["networks"] if item["name"] == "DMZ")
		self.assertEqual([(item["ip"], item["servers"][0]["name"]) for item in dmz["used"]], [("10.10.10.7", "Laptop")])
		self.assertEqual(dmz["used_count"], 1)


class MikrotikTests(unittest.TestCase):
	"""A forward as a RouterOS script to paste into the MikroTik in safe mode: its lists named as the router has them,
	each step skipped where it is there already (1.0.294)"""

	def setUp(self):
		self.found = {"networks": [], "addresses": []}
		network.edit_network(self.found, {"name": "Public", "cidr": "192.0.2.32/28", "gateway": "192.0.2.33"})
		network.edit_network(self.found, {"name": "VLAN3", "cidr": "10.3.0.0/24", "vlan": 3})
		network.edit_network(self.found, {"name": "LAN", "cidr": "192.168.88.0/24"})

	def test_its_own_public_address_gets_lists_1_to_1_loopback_and_its_ports(self):
		network.edit_address(self.found, {"ip": "192.0.2.41", "name": "web-02", "forward": "10.3.0.16", "ports": "80,443"})
		text = network.mikrotik(self.found, "192.0.2.41", "10.3.0.16", "80,443")
		self.assertTrue(text.startswith("# web-02: 192.0.2.41 to 10.3.0.16 (VLAN-3), ports 80,443\n# Safe mode first (Ctrl+X)"))
		self.assertIn(':if ([:len [find where list="VLAN-3"]] = 0) do={ add list="VLAN-3" address=10.3.0.0/24 }', text)
		self.assertIn(':if ([:len [find where list="VLAN-3 -> WEB-02"]] = 0) do={ add list="VLAN-3 -> WEB-02" address=10.3.0.16 }', text)
		# The 8th after the gateway of Public: PUBLIC-7, or the list it is in already (the router's old WAN-7 too)
		self.assertIn(':local wanlist "PUBLIC-7 -> WEB-02"', text)
		self.assertIn(':local wan [find where address="192.0.2.41" and list~"^(WAN|PUBLIC)"]', text)
		self.assertIn('add chain=srcnat action=src-nat src-address-list="VLAN-3 -> WEB-02" to-addresses=192.0.2.41 place-before=($loop->0)', text)
		self.assertIn('add chain=srcnat action=masquerade src-address-list="VLAN-3" dst-address-list="VLAN-3 -> WEB-02" place-before=($out->0)', text)
		self.assertIn("add chain=dstnat action=dst-nat dst-address-list=$wanlist protocol=tcp dst-port=80,443 to-addresses=10.3.0.16 }", text)
		# One block, so its locals live through it; braces balanced
		self.assertEqual(text.count("{"), text.count("}"))
		self.assertTrue(text.rstrip().endswith("}"))

	def test_a_shared_public_address_has_no_1_to_1(self):
		network.edit_address(self.found, {"ip": "192.0.2.34", "name": "master", "forward": "10.3.0.5", "ports": "80,443"})
		network.edit_address(self.found, {"ip": "192.0.2.34", "name": "pve01", "forward": "192.168.88.110", "ports": "8110"})
		text = network.mikrotik(self.found, "192.0.2.34", "192.168.88.110", "8110")
		self.assertNotIn("action=src-nat", text)
		self.assertIn(':local wanlist "PUBLIC-0 -> PVE01"', text)
		self.assertIn('list="LAN -> PVE01"', text)
		self.assertIn("protocol=tcp dst-port=8110 to-addresses=192.168.88.110", text)

	def test_its_name_is_found_or_asked_for(self):
		network.edit_address(self.found, {"ip": "192.0.2.42", "forward": "10.3.0.17", "ports": "80,443"}, known={"10.3.0.17": [{"name": "web-01"}]})
		text = network.mikrotik(self.found, "192.0.2.42", "10.3.0.17", "80,443", {"10.3.0.17": [{"name": "web-01", "source": "servers"}]})
		self.assertIn('"VLAN-3 -> WEB-01"', text)
		with self.assertRaisesRegex(ValueError, "used by"):
			network.mikrotik(self.found, "192.0.2.42", "10.3.0.17", "80,443", {})
		with self.assertRaisesRegex(ValueError, "Unknown forward"):
			network.mikrotik(self.found, "192.0.2.43", "10.3.0.18", "")

	def test_loopback_is_only_from_its_own_network(self):
		"""The mail server in the DMZ got a loopback and list from VLAN-3, where the servers are: VLAN-3 reaches it through
		the router without one, and the mail server must see the VLAN's own addresses to relay for them"""
		network.edit_network(self.found, {"name": "DMZ", "cidr": "10.10.10.0/24", "vlan": 10})
		network.edit_address(self.found, {"ip": "192.0.2.46", "name": "mail", "forward": "10.10.10.100", "ports": "25,80,443"})
		known = {"10.3.0.16": [{"name": "web-02", "source": "servers"}], "192.0.2.41": [{"name": "web-02", "source": "servers", "public": True}]}
		text = network.mikrotik(self.found, "192.0.2.46", "10.10.10.100", "25,80,443", known)
		self.assertIn('add chain=srcnat action=masquerade src-address-list="DMZ" dst-address-list="DMZ -> MAIL"', text)
		self.assertIn(':if ([:len [find where list="DMZ"]] = 0) do={ add list="DMZ" address=10.10.10.0/24 }', text)
		self.assertNotIn('"VLAN-3"', text)
		# Port 25 is more than the web's: said open to everyone
		self.assertIn("# Open to everyone", text)
		network.edit_address(self.found, {"ip": "192.0.2.41", "name": "web-02", "forward": "10.3.0.16", "ports": "80,443"})
		self.assertNotIn("# Open to everyone", network.mikrotik(self.found, "192.0.2.41", "10.3.0.16", "80,443", known))

	def test_no_loopback_from_another_network(self):
		"""linux-01's script had a DMZ loopback and list only because the mail server is in the DMZ: it runs no sites"""
		network.edit_network(self.found, {"name": "DMZ", "cidr": "10.10.10.0/24", "vlan": 10})
		network.edit_address(self.found, {"ip": "192.0.2.42", "name": "web-01", "forward": "10.3.0.17", "ports": "80,443"})
		known = network.known_servers({"web-01": {"host": "10.3.0.17"}, "mail": {"host": "10.10.10.100", "mailcow": True}})
		text = network.mikrotik(self.found, "192.0.2.42", "10.3.0.17", "80,443", known)
		self.assertIn('add chain=srcnat action=masquerade src-address-list="VLAN-3" dst-address-list="VLAN-3 -> WEB-01"', text)
		self.assertNotIn('"DMZ"', text)

	def test_two_public_networks_never_give_the_same_list(self):
		"""Each public network counted from 0 after its gateway as WAN-n: a /24 and a /28 both had a WAN-3"""
		network.edit_network(self.found, {"name": "AdeoDC", "cidr": "198.51.100.0/24", "gateway": "198.51.100.1"})
		network.edit_address(self.found, {"ip": "192.0.2.37", "name": "web-01", "forward": "10.3.0.17", "ports": "80,443"})
		network.edit_address(self.found, {"ip": "198.51.100.5", "name": "web-01", "forward": "10.3.0.17", "ports": "8080"})
		first = network.mikrotik(self.found, "192.0.2.37", "10.3.0.17", "80,443")
		second = network.mikrotik(self.found, "198.51.100.5", "10.3.0.17", "8080")
		self.assertIn(':local wanlist "PUBLIC-3 -> WEB-01"', first)
		self.assertIn(':local wanlist "ADEODC-3 -> WEB-01"', second)
		self.assertIn('list~"^(WAN|ADEODC)"', second)
		# A name with what a regex reads as its own: kept literal
		self.assertEqual(network.wan_prefix({"name": "Net.1+", "cidr": "203.0.113.0/24"}, "203.0.113.9"), "NET.1+")

	def test_a_name_cannot_break_out_of_its_quotes(self):
		network.edit_address(self.found, {"ip": "192.0.2.41", "name": 'a"b $x', "forward": "10.3.0.16"})
		text = network.mikrotik(self.found, "192.0.2.41", "10.3.0.16", "")
		self.assertIn('"VLAN-3 -> A\\"B-\\$X"', text)
		# No ports: every port forwarded
		self.assertIn("dst-address-list=$wanlist to-addresses=10.3.0.16", text)

	def test_network_shows_it_and_changes_nothing_on_the_router(self):
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('iconAction(unifi ? "sliders" : "terminal", "blue", `${unifi ? "UniFi port forward" : "MikroTik script"} for ${item.ip} to ${written.forward}`', source)
		self.assertIn("/api/network/router?", source)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn("found = (_network.unifi if router == \"unifi\" else _network.mikrotik)(store", app)

	def test_one_address_with_the_providers_gateway(self):
		"""One public address at home (93.161.56.227/32 from the provider) could not be added: its gateway is outside it"""
		network.edit_network(self.found, {"name": "Home", "cidr": "203.0.113.227/32", "gateway": "203.0.113.1", "router": "unifi"})
		home = next(item for item in self.found["networks"] if item["name"] == "Home")
		self.assertEqual((home["cidr"], home["gateway"], home["router"]), ("203.0.113.227/32", "203.0.113.1", "unifi"))
		# A bigger network still keeps its gateway in it
		with self.assertRaisesRegex(ValueError, "not in"):
			network.edit_network(self.found, {"name": "Other", "cidr": "203.0.113.64/28", "gateway": "203.0.113.1"})
		with self.assertRaisesRegex(ValueError, "/32"):
			network.edit_network(self.found, {"name": "Other", "cidr": "203.0.113.227/34"})
		# Its list on a MikroTik: its name alone, nothing to count from
		self.assertEqual(network.wan_prefix(home, "203.0.113.227"), "HOME")
		listed = next(item for item in network.overview(self.found)["networks"] if item["name"] == "Home")
		self.assertEqual(listed["next_free"], "203.0.113.227")

	def test_a_unifi_network_gets_the_fields_of_a_port_forward(self):
		network.edit_network(self.found, {"name": "Home", "cidr": "203.0.113.227/32", "gateway": "203.0.113.1", "router": "unifi"})
		network.edit_address(self.found, {"ip": "203.0.113.227", "name": "homer", "forward": "192.168.88.200", "ports": "80,443"})
		self.assertEqual(network.router_of(self.found, "203.0.113.227"), "unifi")
		self.assertEqual(network.router_of(self.found, "192.0.2.41"), "mikrotik")
		fields = dict(network.unifi(self.found, "203.0.113.227", "192.168.88.200", "80,443"))
		self.assertEqual(fields["Name"], "homer")
		self.assertEqual((fields["Port"], fields["Forward IP"], fields["Forward Port"], fields["Protocol"]), ("80,443", "192.168.88.200", "80,443", "TCP"))
		# Another forward from the one address, on its own port
		network.edit_address(self.found, {"ip": "203.0.113.227", "name": "nas", "forward": "192.168.88.201", "ports": "5000"})
		self.assertEqual(dict(network.unifi(self.found, "203.0.113.227", "192.168.88.201", "5000"))["Port"], "5000")

	def test_the_router_is_kept_and_checked(self):
		network.edit_network(self.found, {"name": "Home", "cidr": "203.0.113.0/28", "router": "unifi"})
		home = next(item for item in self.found["networks"] if item["name"] == "Home")
		# Changed without saying its router (an older page): kept
		network.edit_network(self.found, {"name": "Home", "cidr": "203.0.113.0/28", "note": "x"}, home["id"])
		self.assertEqual(next(item for item in self.found["networks"] if item["id"] == home["id"])["router"], "unifi")
		with self.assertRaisesRegex(ValueError, "MikroTik or UniFi"):
			network.edit_network(self.found, {"name": "Home", "cidr": "203.0.113.0/28", "router": "cisco"}, home["id"])
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('router: values.router.value', source)
		self.assertIn("router.hidden = !match || ipNumber(match[1]) === null || ipInternal(match[1]);", source)
