"""ZeroTier on a server (harbor server zerotier): installed in its two roles, networks joined without harm to the server's own, and networks run here"""
import ipaddress
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from harbor.cli import main
from harbor.core.system import RecordingSystem, Result, Stop
from harbor.server import zerotier

NWID = "8056c2e21c000001"
ADDRESSES = json.dumps([{"ifname": "lo", "addr_info": [{"local": "127.0.0.1", "prefixlen": 8}]},
	{"ifname": "eth0", "addr_info": [{"local": "10.1.3.17", "prefixlen": 24}, {"local": "fe80::1", "prefixlen": 64}]},
	{"ifname": "ztabcdef", "addr_info": [{"local": "10.50.0.4", "prefixlen": 24}]}])


class Service:
	"""ZeroTier's own API, as version 1.14.2 answers (controller/EmbeddedNetworkController.cpp, service/OneService.cpp)"""

	def __init__(self, address="a1b2c3d4e5"):
		self.address, self.joined, self.hosted, self.members, self.calls = address, {}, {}, {}, []

	def __call__(self, system, method, path, body=None):
		self.calls.append((method, path, body))
		parts = path.strip("/").split("/")
		if path == "/status":
			return {"address": self.address, "online": True, "version": "1.14.2"}
		if path == "/peer":
			return [{"address": "1111111111", "version": "1.16.2", "paths": [{"active": True, "expired": False, "address": "192.0.2.7/9993"}]}]
		if path == "/network":
			for nwid, network in self.joined.items():
				me = self.members.get(nwid, {}).get(self.address)
				if nwid in self.hosted and me and me.get("authorized"):
					network.update(status="OK", routes=self.hosted[nwid].get("routes") or [], assignedAddresses=[f"{address}/24" for address in me.get("ipAssignments") or []])
			return list(self.joined.values())
		if parts[0] == "network":
			if method == "POST":
				self.joined.setdefault(parts[1], {"id": parts[1], "status": "REQUESTING_CONFIGURATION", "routes": [], "assignedAddresses": []})
			if method == "DELETE":
				self.joined.pop(parts[1], None)
			return {}
		if path == "/unstable/controller/network":
			return {"data": list(self.hosted.values())}
		if parts[0] == "unstable":
			return {"data": list(self.members.get(parts[3], {}).values())}
		nwid = parts[2]
		if len(parts) == 3:
			if method == "POST" and nwid.endswith("______"):
				nwid = nwid[:10] + "00abcd"
				self.hosted[nwid] = {"id": nwid}
			if nwid not in self.hosted:
				return None
			if method == "DELETE":
				return self.hosted.pop(nwid)
			self.hosted[nwid].update(body or {})
			return self.hosted[nwid]
		members = self.members.setdefault(nwid, {})
		if method == "DELETE":
			return members.pop(parts[4])
		return members.setdefault(parts[4], {"id": parts[4], "vMajor": -1, "vMinor": -1, "vRev": -1}).update(body or {}) or {}


class ZerotierTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		for name in ("etc/apt/sources.list.d", "var/lib/zerotier-one"):
			(self.root / name).mkdir(parents=True)
		self.ubuntu("resolute")
		self.service = Service()
		patch = mock.patch.object(zerotier, "call", self.service)
		patch.start()
		self.addCleanup(patch.stop)

	def ubuntu(self, codename):
		(self.root / "etc/os-release").write_text(f"ID=ubuntu\nVERSION_CODENAME={codename}\n")

	def system(self, **answers):
		return RecordingSystem(root=self.root, answers={"ip -j addr": ADDRESSES, "hostname -f": "web.example.com", **answers})

	def settings(self, nwid=NWID):
		return (self.root / f"var/lib/zerotier-one/networks.d/{nwid}.local.conf").read_text().splitlines()[0]

	def test_a_client_gets_the_newest(self):
		system = self.system(**{"dpkg -s": Result(1)})
		zerotier.install(system, "client")
		system.finished()
		self.assertIn("apt-get install -y --allow-downgrades zerotier-one", system.commands)
		self.assertIn("/debian/resolute resolute main", (self.root / "etc/apt/sources.list.d/harbor-zerotier.list").read_text())
		self.assertFalse((self.root / zerotier.PIN.lstrip("/")).exists())
		self.assertIn("BEGIN PGP PUBLIC KEY BLOCK", (self.root / zerotier.KEYRING.lstrip("/")).read_text())

	def test_a_network_server_gets_the_version_free_to_use_and_keeps_it(self):
		"""1.16's controller needs a paid licence in a company; 1.14.2 is not built for 26.04, so 24.04's is taken"""
		(self.root / "etc/apt/sources.list.d/zerotier.list").write_text("deb …\n")
		system = self.system(**{"dpkg -s": Result(1)})
		zerotier.install(system, "server")
		self.assertIn("apt-get install -y --allow-downgrades zerotier-one=1.14.2", system.commands)
		self.assertIn("/debian/noble noble main", (self.root / "etc/apt/sources.list.d/harbor-zerotier.list").read_text())
		self.assertIn("Pin: version 1.14.2", (self.root / zerotier.PIN.lstrip("/")).read_text())
		self.assertFalse((self.root / "etc/apt/sources.list.d/zerotier.list").exists())
		self.assertEqual(zerotier.load(system)["role"], "server")

	def test_an_ubuntu_without_packages_is_refused(self):
		self.ubuntu("plucky")
		system = self.system(**{"dpkg -s": Result(1)})
		with self.assertRaises(Stop):
			zerotier.install(system, "client")
		self.assertFalse([line for line in system.commands if line.startswith("apt-get")])

	def test_a_server_with_networks_is_not_made_a_client(self):
		self.service.hosted[NWID] = {"id": NWID}
		with self.assertRaisesRegex(Stop, "runs 1 network"):
			zerotier.install(self.system(), "client")

	def test_a_client_in_a_network_is_not_made_a_server(self):
		system = self.system()
		zerotier.join(system, NWID)
		with self.assertRaisesRegex(Stop, "in 1 network: leave it"):
			zerotier.install(system, "server")
		self.assertFalse([line for line in system.commands if line.startswith("apt-get")])
		zerotier.leave(system, NWID)
		zerotier.install(system, "server")
		self.assertEqual(zerotier.load(system)["role"], "server")

	def test_joined_it_takes_nothing_until_it_is_let_in(self):
		system = self.system()
		zerotier.join(system, NWID.upper())
		self.assertEqual(self.settings(), "allowManaged=0")
		self.assertEqual(self.service.joined[NWID]["status"], "REQUESTING_CONFIGURATION")
		self.assertEqual([body for method, path, body in self.service.calls if method == "POST"][0]["allowManaged"], False)
		self.assertTrue(zerotier.status(system)["networks"][0]["pending"])
		self.assertEqual(zerotier.settle(system), [])
		# Let in: its own addresses, and not its route to another network
		self.service.joined[NWID].update(status="OK", assignedAddresses=["10.60.0.9/24"], routes=[{"target": "10.60.0.0/24", "via": None}, {"target": "10.0.0.0/8", "via": "10.60.0.1"}])
		self.assertEqual(zerotier.settle(system), [NWID])
		self.assertEqual(self.settings(), "allowManaged=10.60.0.0/24")
		self.assertIn("systemctl restart zerotier-one", system.commands)
		self.assertFalse(zerotier.status(system)["networks"][0]["pending"])

	def test_all_its_routes_when_asked_for(self):
		network = {"assignedAddresses": ["10.60.0.9/24"], "routes": [{"target": "10.60.0.0/24", "via": None}, {"target": "10.0.0.0/8", "via": "10.60.0.1"}, {"target": "0.0.0.0/0", "via": "10.60.0.1"}]}
		own = zerotier.own_networks(self.system())
		# Never the way to everything
		self.assertEqual(zerotier.wanted(network, "all", own), (["10.0.0.0/8", "10.60.0.0/24"], ""))

	def test_a_network_on_the_servers_own_is_not_put_to_use(self):
		"""A route to the network the server is on would cut it off"""
		system = self.system()
		own = zerotier.own_networks(system)
		self.assertEqual([(str(net), card) for net, card in own], [("10.1.3.0/24", "eth0")])
		self.assertIn("eth0", zerotier.wanted({"routes": [{"target": "10.1.0.0/16", "via": None}]}, "own", own)[1])
		self.assertIn("eth0", zerotier.wanted({"routes": [{"target": "10.60.0.0/24"}, {"target": "10.1.3.0/25", "via": "10.60.0.1"}]}, "all", own)[1])
		zerotier.join(system, NWID)
		self.service.joined[NWID].update(status="OK", routes=[{"target": "10.1.3.0/24", "via": None}])
		self.assertEqual(zerotier.settle(system), [])
		self.assertEqual(self.settings(), "allowManaged=0")
		self.assertIn("own network", zerotier.status(system)["networks"][0]["conflict"])

	def in_use(self, routes="own"):
		"""A client in a network that has other networks behind it, one on the internet, and the way to everything"""
		system = self.system()
		zerotier.join(system, NWID, routes)
		self.service.joined[NWID].update(status="OK", allowManaged=True, mac="c6:00:00:00:00:01", type="PRIVATE", assignedAddresses=["10.60.0.9/24"], routes=[{"target": "10.60.0.0/24", "via": None},
			{"target": "10.80.0.0/16", "via": "10.60.0.1"}, {"target": "8.8.8.0/24", "via": "10.60.0.1"}, {"target": "0.0.0.0/0", "via": "10.60.0.1"}])
		zerotier.settle(system)
		return system

	def taken(self, system):
		return [route["target"] for route in zerotier.status(system)["networks"][0]["managed"] if route["taken"]]

	def test_what_it_takes_is_shown_and_changed(self):
		"""A network joined could only be left: nothing said which routes were taken, and none of it could be changed"""
		system = self.in_use()
		shown = zerotier.status(system)["networks"][0]
		self.assertEqual((shown["choice"], shown["mac"], shown["type"], shown["offers"]), ("own", "c6:00:00:00:00:01", "private", {"public": True, "default": True}))
		self.assertEqual(self.taken(system), ["10.60.0.0/24"])
		zerotier.take(system, NWID, "all")
		self.assertEqual(self.settings(), "allowManaged=10.60.0.0/24,10.80.0.0/16,8.8.8.0/24")
		# One on the internet needs its own yes, as in ZeroTier
		self.assertEqual(self.taken(system), ["10.60.0.0/24", "10.80.0.0/16"])
		zerotier.take(system, NWID, "all", public=True, default=True)
		text = (self.root / f"var/lib/zerotier-one/networks.d/{NWID}.local.conf").read_text()
		self.assertEqual(text, "allowManaged=10.60.0.0/24,10.80.0.0/16,8.8.8.0/24,0.0.0.0/0\nallowGlobal=1\nallowDefault=1\nallowDNS=0\n")
		self.service.joined[NWID].update(allowGlobal=True, allowDefault=True)
		self.assertEqual(len(self.taken(system)), 4)
		self.assertEqual(zerotier.status(system)["networks"][0]["allow"], {"public": True, "default": True})
		zerotier.take(system, NWID, "none")
		self.assertEqual((self.settings(), zerotier.load(system)["pending"]), ("allowManaged=0", []))

	def test_what_would_cut_it_off_is_not_taken(self):
		system = self.in_use()
		self.service.joined[NWID]["routes"].append({"target": "10.1.3.0/24", "via": "10.60.0.1"})
		with self.assertRaisesRegex(Stop, "own network"):
			zerotier.take(system, NWID, "all")
		self.assertEqual((self.settings(), zerotier.load(system)["routes"], zerotier.load(system)["pending"]), ("allowManaged=10.60.0.0/24", {NWID: "own"}, []))
		for values in (("own", False, True), ("some",)):
			with self.assertRaises(Stop):
				zerotier.take(system, NWID, *values)
		with self.assertRaisesRegex(Stop, "not in the network"):
			zerotier.take(system, NWID[:-1] + "2", "own")

	def test_one_joined_by_hand_is_shown_as_it_is(self):
		system = self.system()
		self.service.joined[NWID] = {"id": NWID, "status": "OK", "allowManaged": True, "assignedAddresses": ["10.60.0.9/24"], "routes": [{"target": "10.60.0.0/24", "via": None}, {"target": "10.80.0.0/16", "via": "10.60.0.1"}]}
		self.assertEqual((zerotier.status(system)["networks"][0]["choice"], len(self.taken(system))), ("all", 2))
		self.service.joined[NWID]["allowManaged"] = False
		self.assertEqual((zerotier.status(system)["networks"][0]["choice"], self.taken(system)), ("none", []))

	def test_changed_while_it_waits_it_is_used_as_changed(self):
		system = self.system()
		zerotier.join(system, NWID)
		zerotier.take(system, NWID, "all")
		self.assertEqual((self.settings(), zerotier.status(system)["networks"][0]["choice"]), ("allowManaged=0", "all"))

	def test_left(self):
		system = self.system()
		zerotier.join(system, NWID)
		zerotier.leave(system, NWID)
		self.assertEqual(zerotier.load(system), {"role": "", "routes": {}, "pending": [], "extras": {}})
		self.assertFalse((self.root / f"var/lib/zerotier-one/networks.d/{NWID}.local.conf").exists())

	def test_a_network_run_here(self):
		system = self.system()
		with self.assertRaisesRegex(Stop, "client"):
			zerotier.create(system, "Office", "10.70.0.0/24")
		zerotier.save(system, {"role": "server", "routes": {}, "pending": []})
		nwid = zerotier.create(system, "Office", "10.70.0.0/24")
		made = self.service.hosted[nwid]
		self.assertTrue(made["private"])
		self.assertEqual(made["ipAssignmentPools"], [{"ipRangeStart": "10.70.0.1", "ipRangeEnd": "10.70.0.254"}])
		for taken in ("10.70.0.0/16", "10.1.3.0/24", "8.8.8.0/24", "nothing", "10.70.1.1/24"):
			with self.assertRaises(Stop, msg=taken):
				zerotier.create(system, "Second", taken)
		zerotier.set_member(system, nwid, "1111111111", authorized=True, name="Laptop")
		zerotier.set_member(system, nwid, "2222222222", authorized=False)
		shown = zerotier.status(system)
		self.assertEqual([(item["id"], item["authorized"], item["online"], item["from"], item["version"]) for item in shown["hosted"][0]["members"] if not item.get("here")],
			[("2222222222", False, False, "", ""), ("1111111111", True, True, "192.0.2.7", "1.16.2")])
		self.assertFalse(any(ipaddress.ip_network(shown["suggested"]).overlaps(ipaddress.ip_network(net)) for net in ("10.70.0.0/24", "10.1.3.0/24")))
		# Its own server is in it from the start
		self.assertTrue(self.service.members[nwid]["a1b2c3d4e5"]["authorized"])
		zerotier.delete(system, nwid)
		self.assertEqual((self.service.hosted, self.service.joined), ({}, {}))

	def network(self, **answers):
		"""A network run here with this server and a laptop in it"""
		system = self.system(**answers)
		zerotier.save(system, {"role": "server", "routes": {}, "pending": []})
		nwid = zerotier.create(system, "Office", "10.70.0.0/24")
		zerotier.set_member(system, nwid, "1111111111", authorized=True, name="Laptop", addresses=["10.70.0.26"])
		return system, nwid

	def test_the_server_is_in_the_network_it_runs(self):
		"""The controller is no member of its networks: nothing answered at .1, though the network was made and joined"""
		system, nwid = self.network()
		self.assertEqual(self.service.members[nwid]["a1b2c3d4e5"]["ipAssignments"], ["10.70.0.1"])
		self.assertEqual(self.settings(nwid), "allowManaged=10.70.0.0/24")
		shown = zerotier.status(system)["hosted"][0]
		self.assertEqual((shown["address"], shown["routes"], shown["pool"]), ("10.70.0.1", [], None))
		zerotier.remove_member(system, nwid, "a1b2c3d4e5")
		self.assertEqual((self.service.joined, list(self.service.members[nwid])), ({}, ["1111111111"]))
		self.assertEqual(zerotier.status(system)["hosted"][0]["address"], "")
		zerotier.join(system, nwid)
		self.assertEqual(self.service.members[nwid]["a1b2c3d4e5"]["ipAssignments"], ["10.70.0.1"])

	def test_one_reached_through_relays_is_online(self):
		"""A member with no direct path was shown as offline, without its version"""
		member = {"id": "1111111111", "authorized": True, "vMajor": 1, "vMinor": 16, "vRev": 2}
		shown = zerotier.shown_member(member, {"1111111111": {"version": "-1.-1.-1", "paths": []}})
		self.assertEqual((shown["online"], shown["relayed"], shown["from"], shown["version"]), (True, True, "", "1.16.2"))
		self.assertFalse(zerotier.shown_member(member, {})["online"])

	def test_a_route_through_this_server_is_passed_on(self):
		system, nwid = self.network()
		zerotier.change(system, nwid, {"routes": [{"target": "10.1.3.0/24", "via": "here"}, {"target": "192.168.9.0/24", "via": "10.70.0.26"}]})
		self.assertEqual(self.service.hosted[nwid]["routes"], [{"target": "10.70.0.0/24", "via": None}, {"target": "10.1.3.0/24", "via": "10.70.0.1"}, {"target": "192.168.9.0/24", "via": "10.70.0.26"}])
		text = (self.root / zerotier.RULES.lstrip("/")).read_text()
		self.assertIn('ip saddr 10.70.0.0/24 ip daddr 10.1.3.0/24 oifname != "zt*" masquerade', text)
		self.assertIn('iifname "zt*" drop', text)
		self.assertNotIn("192.168.9.0", text)
		self.assertIn("sysctl -q -w net.ipv4.ip_forward=1", system.commands)
		self.assertIn(f"systemctl enable {zerotier.RULES_UNIT}", system.commands)
		self.assertEqual([route["here"] for route in zerotier.status(system)["hosted"][0]["routes"]], [True, False])
		# Its own network is no conflict for the server itself
		network = {"assignedAddresses": ["10.70.0.1/24"], "routes": self.service.hosted[nwid]["routes"][:2]}
		self.assertEqual(zerotier.wanted(network, "all", zerotier.own_networks(system)), (["10.70.0.0/24"], ""))
		with self.assertRaisesRegex(Stop, "routes through this server"):
			zerotier.leave(system, nwid)
		zerotier.change(system, nwid, {"routes": []})
		self.assertFalse((self.root / zerotier.RULES.lstrip("/")).exists())
		self.assertFalse((self.root / zerotier.FORWARD_SYSCTL.lstrip("/")).exists())
		self.assertIn("sysctl -q -w net.ipv4.ip_forward=0", system.commands)

	def test_forwarding_on_already_is_left_as_it_is(self):
		system, nwid = self.network(**{"nft --version": "nftables"})
		switch = self.root / zerotier.FORWARDING.lstrip("/")
		switch.parent.mkdir(parents=True)
		switch.write_text("1\n")
		zerotier.change(system, nwid, {"routes": [{"target": "10.1.3.0/24", "via": "here"}]})
		self.assertNotIn("drop", (self.root / zerotier.RULES.lstrip("/")).read_text())
		zerotier.delete(system, nwid)
		self.assertFalse((self.root / zerotier.RULES.lstrip("/")).exists())
		self.assertFalse([line for line in system.commands if line.startswith("sysctl")])

	def test_a_firewall_that_stops_it_is_said(self):
		system, nwid = self.network(**{"iptables -S FORWARD": "-P FORWARD DROP"})
		with self.assertRaisesRegex(Stop, "firewall"):
			zerotier.change(system, nwid, {"routes": [{"target": "10.1.3.0/24", "via": "here"}]})
		self.assertEqual(len(self.service.hosted[nwid]["routes"]), 1)

	def test_another_range_keeps_each_members_place(self):
		system, nwid = self.network()
		zerotier.change(system, nwid, {"routes": [{"target": "10.1.3.0/24", "via": "here"}]})
		zerotier.change(system, nwid, {"name": "Shop", "subnet": "10.71.0.0/24"})
		self.assertEqual({node: member["ipAssignments"] for node, member in self.service.members[nwid].items()}, {"a1b2c3d4e5": ["10.71.0.1"], "1111111111": ["10.71.0.26"]})
		self.assertEqual(self.service.hosted[nwid]["routes"], [{"target": "10.71.0.0/24", "via": None}, {"target": "10.1.3.0/24", "via": "10.71.0.1"}])
		self.assertEqual(self.service.hosted[nwid]["ipAssignmentPools"], [{"ipRangeStart": "10.71.0.1", "ipRangeEnd": "10.71.0.254"}])
		self.assertEqual(self.settings(nwid), "allowManaged=10.71.0.0/24")
		self.assertIn("ip saddr 10.71.0.0/24", (self.root / zerotier.RULES.lstrip("/")).read_text())
		# This server given another address: its routes follow
		zerotier.set_member(system, nwid, "a1b2c3d4e5", addresses=["10.71.0.5"])
		self.assertEqual(self.service.hosted[nwid]["routes"][1]["via"], "10.71.0.5")

	def test_pool_dns_and_what_is_refused(self):
		system, nwid = self.network()
		zerotier.change(system, nwid, {"pool": {"start": "10.70.0.100", "end": "10.70.0.200"}, "dns": {"domain": "Example.com", "servers": ["10.70.0.1"]}, "broadcast": False})
		shown = zerotier.status(system)["hosted"][0]
		self.assertEqual((shown["pool"], shown["dns"], shown["broadcast"]), ({"start": "10.70.0.100", "end": "10.70.0.200"}, {"domain": "example.com", "servers": ["10.70.0.1"]}, False))
		for values in ({}, {"pool": {"start": "10.70.0.9", "end": "10.70.0.2"}}, {"pool": {"start": "10.9.0.9", "end": "10.9.0.12"}}, {"dns": {"domain": "", "servers": ["10.70.0.1"]}},
				{"dns": {"domain": "a b", "servers": ["10.70.0.1"]}}, {"subnet": "10.1.3.0/24"}, {"routes": "x"}, {"routes": [{"target": "10.70.0.0/25", "via": "here"}]},
				{"routes": [{"target": "192.168.9.0/24", "via": "10.99.0.1"}]}, {"routes": [{"target": "192.168.9.0/24\n", "via": "x"}]}, {"routes": [{"target": "192.168.9.0/24", "via": "here"}] * 2}):
			with self.assertRaises(Stop, msg=values):
				zerotier.change(system, nwid, values)
		for addresses in (["10.70.0.1"], ["10.70.0.255"], ["10.9.0.4"], ["x"]):
			with self.assertRaises(Stop, msg=addresses):
				zerotier.set_member(system, nwid, "1111111111", addresses=addresses)

	def test_a_member_is_shut_out_before_it_is_deleted(self):
		"""One deleted alone comes back by itself while it is online"""
		self.service.hosted[NWID] = {"id": NWID}
		zerotier.remove_member(self.system(), NWID, "1111111111")
		self.assertEqual([(method, body) for method, path, body in self.service.calls if path.endswith("1111111111")], [("POST", {"authorized": False}), ("DELETE", None)])

	def test_ids_are_checked_before_they_go_into_a_path(self):
		for value in ("", "../../x", "8056c2e21c00000", "zz56c2e21c000001"):
			with self.assertRaises(Stop):
				zerotier.leave(self.system(), value)

	def test_removed_keeps_its_identity_unless_told(self):
		system = self.system()
		(self.root / "var/lib/zerotier-one/identity.secret").write_text("x")
		self.assertEqual(main(["server", "zerotier", "remove"], system), 0)
		self.assertTrue((self.root / "var/lib/zerotier-one/identity.secret").exists())
		self.assertEqual(main(["server", "zerotier", "remove", "--delete-data"], self.system()), 0)
		self.assertFalse((self.root / "var/lib/zerotier-one").exists())

	def test_one_removed_is_gone_though_dpkg_remembers_its_settings(self):
		"""Remove left the package as config-files, which dpkg -s answers yes to: it was shown as a stopped client"""
		self.assertEqual(zerotier.status(self.system(**{"dpkg -s": Result(0, "Package: zerotier-one\nStatus: deinstall ok config-files\n")})), {"installed": False})
		self.assertTrue(zerotier.installed(self.system(**{"dpkg -s": Result(0, "Package: zerotier-one\nStatus: install ok installed\n")})))
		system = self.system()
		zerotier.remove(system)
		self.assertIn("apt-get purge -y zerotier-one", system.commands)

	def test_a_stopped_one_is_still_known_by_its_files(self):
		home = self.root / "var/lib/zerotier-one"
		(home / "networks.d").mkdir()
		(home / "identity.public").write_text("a1b2c3d4e5:0:abc")
		for name in (f"{NWID}.conf", f"{NWID}.local.conf"):
			(home / "networks.d" / name).write_text("")
		with mock.patch.object(zerotier, "call", side_effect=zerotier.NotAnswering("no")):
			found = zerotier.status(self.system())
		self.assertEqual((found["address"], found["member_of"], found["running"]), ("a1b2c3d4e5", [NWID], False))

	def test_stopped_or_not_there(self):
		self.assertEqual(zerotier.status(self.system(**{"dpkg -s": Result(1)})), {"installed": False})
		with mock.patch.object(zerotier, "call", side_effect=zerotier.NotAnswering("no")):
			self.assertFalse(zerotier.status(self.system())["running"])


if __name__ == "__main__":
	unittest.main()
