"""ZeroTier on this server (Settings, Software, ZeroTier; harbor server zerotier): installed as a client that joins
networks, or as a network server, whose own controller runs networks here with no ZeroTier Central.

Two versions of the one package, zerotier-one. A client gets the newest. A network server gets 1.14.2, held there: the
controller of 1.16 and later may be used commercially only with a paid licence, while 1.14.2's allowed use within a
company, and became the Apache License 2.0 on 2026-01-01 (LICENSE.txt at that tag). The repository's signing key comes
with Harbor (templates/apt/zerotier.asc), so an install trusts nothing fetched along the way.

A network says which addresses and routes its members take. One with a route to this server's own network could cut the
server off, so a network joined here is given nothing until it has been looked at (settle): then the addresses of the
network itself, and its routes to other networks only when they were asked for.

A controller only says who is in a network and with which address: it is not in it itself. So a network made here is
joined by its own server too, with the range's first address. A route through this server does nothing unless the server
passes the traffic on: that is set up with the route and gone with the last of them (sync_forwards)."""
import ipaddress
import json
import os
from pathlib import Path
import random
import re
import shutil
import urllib.error
import urllib.request

from harbor.core.system import Stop

PACKAGE = "zerotier-one"
HOME = "/var/lib/zerotier-one"
STATE = "/var/lib/harbor/zerotier.json"
KEY = Path(__file__).resolve().parents[2] / "templates/apt/zerotier.asc"
KEYRING = "/etc/apt/keyrings/harbor-zerotier.asc"
LISTING = "/etc/apt/sources.list.d/harbor-zerotier.list"
# What ZeroTier's own install script writes: the same repository named twice with two keys stops apt
THEIR_LISTING = "/etc/apt/sources.list.d/zerotier.list"
PIN = "/etc/apt/preferences.d/harbor-zerotier"
REPOSITORY = "https://download.zerotier.com/debian"
SERVER_VERSION = "1.14.2"
# Where each Ubuntu's packages are: the newest, and 1.14.2 (not built for 26.04: 24.04's needs nothing 26.04 has not)
CLIENT_SUITES = {"resolute": "resolute", "noble": "noble", "jammy": "jammy"}
SERVER_SUITES = {"resolute": "noble", "noble": "noble", "jammy": "jammy"}
ROLES = ("client", "server")
# What a server takes from a network: nothing, its own addresses, or its routes to other networks too
CHOICES = ("none", "own", "all")
# And only when asked for: addresses on the internet, and the way to everything
EXTRAS = ("public", "default")
# Traffic passed on for the routes that go through this server: the rules, what loads them at boot, and the kernel's switch
RULES = "/etc/harbor/zerotier-routes.nft"
RULES_UNIT = "harbor-zerotier-routes.service"
FORWARD_SYSCTL = "/etc/sysctl.d/91-harbor-zerotier.conf"
FORWARDING = "/proc/sys/net/ipv4/ip_forward"
# In a route, in place of an address: through this server, whichever address it has
HERE = "here"
DOMAIN = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")
NETWORK_ID = re.compile(r"[0-9a-f]{16}")
NODE_ID = re.compile(r"[0-9a-f]{10}")


class NotAnswering(Stop):
	"""The service on this server does not answer: stopped, or starting"""


def installed(system):
	"""One removed but not purged is still known to dpkg, by its settings alone: not installed"""
	found = system.run("dpkg", "-s", PACKAGE, check=False, capture=True)
	return found.ok and not re.search(r"(?m)^Status: .*config-files$", found.stdout or "")


def network_id(value):
	value = str(value or "").strip().lower()
	if not NETWORK_ID.fullmatch(value):
		raise Stop("A network ID is 16 characters: digits and a to f.")
	return value


def node_id(value):
	value = str(value or "").strip().lower()
	if not NODE_ID.fullmatch(value):
		raise Stop("A node ID is 10 characters: digits and a to f.")
	return value


def clean_name(value):
	value = " ".join(str(value or "").split())
	if not value or len(value) > 64 or not value.isprintable():
		raise Stop("Give a name of at most 64 characters.")
	return value


# ---- what Harbor keeps: the role chosen, and the networks joined here that wait to be looked at
def load(system):
	try:
		found = json.loads(system.path(STATE).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		found = {}
	found = found if isinstance(found, dict) else {}
	return {"role": found.get("role", ""), "routes": dict(found.get("routes") or {}), "pending": list(found.get("pending") or []),
		"extras": dict(found.get("extras") or {})}


def save(system, state):
	path = system.path(STATE)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	temporary.write_text(json.dumps(state) + "\n", encoding="utf-8")
	os.replace(temporary, path)


# ---- the service's own API, on this server alone
def call(system, method, path, body=None):
	"""One call to the service: what it answered, or None when it has no such thing"""
	home = system.path(HOME)
	try:
		token = (home / "authtoken.secret").read_text().strip()
	except OSError:
		raise NotAnswering("ZeroTier has not started on this server yet.") from None
	try:
		port = int((home / "zerotier-one.port").read_text().strip())
	except (OSError, ValueError):
		port = 9993
	request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=None if body is None else json.dumps(body).encode(),
		headers={"X-ZT1-Auth": token, "Content-Type": "application/json"})
	try:
		with urllib.request.urlopen(request, timeout=10) as response:
			text = response.read().decode()
	except urllib.error.HTTPError as error:
		if error.code == 404:
			return None
		raise Stop(f"ZeroTier answered {error.code}.") from None
	except OSError:
		raise NotAnswering("ZeroTier does not answer on this server.") from None
	try:
		return json.loads(text) if text.strip() else {}
	except ValueError:
		raise Stop("ZeroTier answered something that is not JSON.") from None


def wait_until_up(system):
	for _ in range(20):
		try:
			return call(system, "GET", "/status")
		except NotAnswering:
			system.sleep(1)
	raise Stop("ZeroTier was started, but does not answer. See: journalctl -u zerotier-one")


# ---- which of a network's addresses and routes this server takes
def network_of(value):
	try:
		return ipaddress.ip_network(str(value), strict=False)
	except ValueError:
		return None


def own_networks(system):
	"""The networks this server's other cards are on: [(network, interface)]"""
	try:
		cards = json.loads(system.output("ip", "-j", "addr", check=False) or "[]")
	except ValueError:
		cards = []
	found = []
	for card in cards:
		name = card.get("ifname", "")
		if name == "lo" or name.startswith("zt"):
			continue
		for address in card.get("addr_info") or []:
			network = network_of(f"{address.get('local')}/{address.get('prefixlen')}")
			if network and not network.is_link_local:
				found.append((network, name))
	return found


def meets(one, other):
	return one.version == other.version and one.overlaps(other)


def wanted(network, choice, own):
	"""(the networks to take addresses and routes in, why not): the network's own addresses, and with "all" its routes to
	other networks too. Nothing that is this server's own network already"""
	if choice == "none":
		return [], ""
	# A route through this server itself is for the other members: it is there already
	mine = {str(address).split("/")[0] for address in network.get("assignedAddresses") or []}
	routes = [(network_of(route.get("target")), bool(route.get("via"))) for route in network.get("routes") or [] if route.get("via") not in mine]
	direct = {target for target, via in routes if target and not via}
	direct |= {net for net in (network_of(address) for address in network.get("assignedAddresses") or []) if net}
	for target in sorted(direct, key=str):
		card = next((name for net, name in own if meets(net, target)), None)
		if card:
			return [], f"{target} is this server's own network ({card}) too"
	through = {target for target, via in routes if target and via and target.prefixlen} if choice == "all" else set()
	for target in sorted(through, key=str):
		# A wider route does no harm: the server's own, narrower network is still reached directly
		card = next((name for net, name in own if net.version == target.version and target.subnet_of(net)), None)
		if card:
			return [], f"its route to {target} is on this server's own network ({card})"
	return sorted((str(net) for net in direct | through)), ""


def write_settings(system, nwid, allowed, extras=()):
	"""The network's settings file, which the service reads as it starts: the networks allowed, or none"""
	if allowed and "default" in extras:
		# The way to everything is asked for by its own name, beside the switch for it
		allowed = [*allowed, "0.0.0.0/0"]
	folder = system.path(HOME) / "networks.d"
	owner = system.path(HOME).stat()
	folder.mkdir(exist_ok=True)
	path = folder / f"{nwid}.local.conf"
	path.write_text(f"allowManaged={','.join(allowed) or '0'}\nallowGlobal={int('public' in extras)}\nallowDefault={int('default' in extras)}\nallowDNS=0\n")
	# The service runs as a user of its own, and writes the file itself when a setting is changed
	for item in (folder, path):
		if (item.stat().st_uid, item.stat().st_gid) != (owner.st_uid, owner.st_gid):
			os.chown(item, owner.st_uid, owner.st_gid)


def taker(system, network):
	"""Whether this server takes an address or a route of the network, as the service itself decides it
	(OneService::checkIfManagedIsAllowed): asked with its range"""
	listed = []
	try:
		text = (system.path(HOME) / "networks.d" / f"{network['id']}.local.conf").read_text()
		listed = [net for net in map(network_of, (re.findall(r"(?m)^allowManaged=(.*)$", text) or [""])[0].split(",")) if net]
	except OSError:
		pass

	def takes(target):
		if not network.get("allowManaged") or not target:
			return False
		if listed and not any(target.version == net.version and target.subnet_of(net) for net in listed):
			return False
		if not target.prefixlen:
			return bool(network.get("allowDefault"))
		return bool(network.get("allowGlobal")) or not target.is_global
	return takes


def shown_joined(system, network, choice, extras, waits):
	"""What a network joined gives, and what of it this server takes: [managed, allow, offers] as Settings shows them"""
	takes = taker(system, network)
	mine = {str(address).split("/")[0] for address in network.get("assignedAddresses") or []}
	managed = [{"target": route.get("target") or "", "via": route.get("via") or "", "here": route.get("via") in mine,
		"taken": not waits and takes(network_of(route.get("target")))} for route in network.get("routes") or []]
	ranges = [net for net in map(network_of, [*(route["target"] for route in managed), *(network.get("assignedAddresses") or [])]) if net]
	if not waits:
		# As it is now, also where it was joined or changed by hand
		extras = [name for name, key in (("public", "allowGlobal"), ("default", "allowDefault")) if network.get(key)]
		if not network.get("allowManaged"):
			choice = "none"
		elif choice not in ("own", "all"):
			choice = "all" if any(route["taken"] for route in managed if route["via"]) else "own"
	return {"managed": managed, "choice": choice, "allow": {name: name in extras for name in EXTRAS},
		"offers": {"public": any(net.prefixlen and net.is_global for net in ranges), "default": any(not net.prefixlen for net in ranges)}}


def settle(system):
	"""The networks joined here that have let this server in since: looked at, and put to use where they do no harm.
	The IDs of those put to use"""
	state = load(system)
	if not state["pending"]:
		return []
	own = own_networks(system)
	joined = {network["id"]: network for network in call(system, "GET", "/network") or []}
	ranges = {network["id"]: own_range(network) for network in hosted(system)}
	ready = []
	for nwid in state["pending"]:
		if joined.get(nwid, {}).get("status") != "OK":
			continue
		# A network run here whose range was just changed: not looked at before the service has the new one
		if ranges.get(nwid) and ranges[nwid] not in [route.get("target") for route in joined[nwid].get("routes") or []]:
			continue
		choice = state["routes"].get(nwid, "own")
		allowed, conflict = wanted(joined[nwid], choice, own)
		if (allowed or choice == "none") and not conflict:
			write_settings(system, nwid, allowed, state["extras"].get(nwid, ()))
			ready.append(nwid)
	if ready:
		# The service reads the list of networks allowed only as it starts: its API knows on and off alone
		system.run("systemctl", "restart", PACKAGE, capture=True)
		wait_until_up(system)
	gone = [nwid for nwid in state["pending"] if nwid not in joined]
	if ready or gone:
		state["pending"] = [nwid for nwid in state["pending"] if nwid not in ready and nwid not in gone]
		save(system, state)
	return ready


def join(system, nwid, routes="own"):
	nwid = network_id(nwid)
	if routes not in ("own", "all"):
		raise Stop("Take the network's own addresses, or all its routes.")
	if any(network["id"] == nwid for network in call(system, "GET", "/network") or []):
		raise Stop(f"This server is in the network {nwid} already.")
	state = load(system)
	state["routes"][nwid] = routes
	state["extras"].pop(nwid, None)
	state["pending"] = [*[item for item in state["pending"] if item != nwid], nwid]
	save(system, state)
	# Before it is joined: the service reads the file as the network's card is made
	write_settings(system, nwid, [])
	call(system, "POST", f"/network/{nwid}", {"allowManaged": False, "allowGlobal": False, "allowDefault": False, "allowDNS": False})
	me = (call(system, "GET", "/status") or {}).get("address", "")
	network = call(system, "GET", f"/controller/network/{nwid}") if me and nwid.startswith(me) else None
	if network:
		# A network of this server's own lets it in by itself, with the first address free
		from harbor.server.apache import own_name
		values = {"authorized": True, "name": own_name(system).split(".")[0]}
		subnet, members = own_range(network), members_of(system, nwid)
		if subnet and not next((member.get("ipAssignments") for member in members if member_id(member) == me), None):
			address = first_free(subnet, members)
			values.update({"ipAssignments": [address]} if address else {})
		call(system, "POST", f"/controller/network/{nwid}/member/{me}", values)
	put_to_use(system, nwid)


def put_to_use(system, nwid):
	"""Waits a moment for the network to let this server in; settle takes it later when it does not"""
	for _ in range(6):
		system.sleep(1)
		if any(network["id"] == nwid and network.get("status") == "OK" for network in call(system, "GET", "/network") or []):
			settle(system)
			if nwid not in load(system)["pending"]:
				break


def take(system, nwid, routes, public=False, default=False):
	"""What this server takes from a network it is in, changed: put to use at once, or once the network has let it in"""
	nwid = network_id(nwid)
	network = next((item for item in call(system, "GET", "/network") or [] if item["id"] == nwid), None)
	if not network:
		raise Stop(f"This server is not in the network {nwid}.")
	if routes not in CHOICES:
		raise Stop("Take nothing, the network's own addresses, or all its routes.")
	if default and routes != "all":
		raise Stop("All traffic can go through the network only when all its routes are taken.")
	if network.get("status") == "OK":
		conflict = wanted(network, routes, own_networks(system))[1]
		if conflict:
			raise Stop(f"Nothing is changed: {conflict}.")
	state = load(system)
	state["routes"][nwid] = routes
	state["extras"][nwid] = [name for name, on in (("public", public and routes != "none"), ("default", default)) if on]
	state["pending"] = [*[item for item in state["pending"] if item != nwid], nwid]
	save(system, state)
	if nwid in settle(system):
		# Restarted: a moment before it is in its networks again, and the page would show it as connecting
		for _ in range(6):
			if any(item["id"] == nwid and item.get("status") == "OK" for item in call(system, "GET", "/network") or []):
				break
			system.sleep(1)


def leave(system, nwid):
	nwid = network_id(nwid)
	me = (call(system, "GET", "/status") or {}).get("address", "")
	network = call(system, "GET", f"/controller/network/{nwid}") if me and nwid.startswith(me) else None
	if network and any(address_in(network, route.get("via"), me, system) for route in network.get("routes") or []):
		raise Stop("The network has routes through this server: remove them first.")
	call(system, "DELETE", f"/network/{nwid}")
	(system.path(HOME) / "networks.d" / f"{nwid}.local.conf").unlink(missing_ok=True)
	state = load(system)
	state["routes"].pop(nwid, None)
	state["extras"].pop(nwid, None)
	state["pending"] = [item for item in state["pending"] if item != nwid]
	save(system, state)
	if network:
		# Off its own list too: it would stand there as a member that never comes
		call(system, "POST", f"/controller/network/{nwid}/member/{me}", {"authorized": False})
		call(system, "DELETE", f"/controller/network/{nwid}/member/{me}")


# ---- the networks this server runs
def hosted(system):
	"""The networks of this server's own controller, as it has them; [] where it has none"""
	return (call(system, "GET", "/unstable/controller/network") or {}).get("data") or []


def host_network(system, nwid):
	found = call(system, "GET", f"/controller/network/{network_id(nwid)}")
	if not found:
		raise Stop(f"This server runs no network {nwid}.")
	return found


def member_id(member):
	return member.get("id") or member.get("address") or ""


def members_of(system, nwid):
	return (call(system, "GET", f"/unstable/controller/network/{nwid}/member") or {}).get("data") or []


def address_in(network, address, node, system):
	"""Whether the address is the member's in this network"""
	return bool(address) and any(member_id(member) == node and address in (member.get("ipAssignments") or []) for member in members_of(system, network["id"]))


def own_range(network):
	"""The range its members have their addresses in: the first IPv4 route that goes nowhere else"""
	return next((route["target"] for route in network.get("routes") or [] if not route.get("via") and ":" not in route["target"]), "")


def first_free(subnet, members):
	taken = {address for member in members for address in member.get("ipAssignments") or []}
	return next((str(address) for address in ipaddress.IPv4Network(subnet).hosts() if str(address) not in taken), "")


def private_subnet(value):
	try:
		subnet = ipaddress.IPv4Network(str(value or "").strip())
	except ValueError:
		raise Stop("Give the network as an address range, such as 10.20.30.0/24.") from None
	if not subnet.is_private or not 8 <= subnet.prefixlen <= 29:
		raise Stop("Use a private range between /8 and /29, such as 10.20.30.0/24.")
	return subnet


def free_range(system, subnet, but=""):
	"""Refused where this server, or another network it runs, has the range already"""
	for net, card in own_networks(system):
		if meets(net, subnet):
			raise Stop(f"{subnet} is this server's own network ({card}) already: choose another range.")
	for network in hosted(system):
		if network["id"] != but and any(meets(target, subnet) for target in (network_of(route.get("target")) for route in network.get("routes") or []) if target):
			raise Stop(f"{subnet} is used by the network {network.get('name') or network['id']} already: choose another range.")


def pool_of(subnet):
	return {"ipRangeStart": str(subnet[1]), "ipRangeEnd": str(subnet[-2])}


def create(system, name, subnet):
	"""A network made here, private: each member is let in by hand. This server is in it from the start. Its ID"""
	name, subnet = clean_name(name), private_subnet(subnet)
	if load(system)["role"] != "server":
		raise Stop("This server is a client: set it up as a network server first.")
	free_range(system, subnet)
	me = call(system, "GET", "/status")["address"]
	made = call(system, "POST", f"/controller/network/{me}______", {"name": name, "private": True, "v4AssignMode": {"zt": True},
		"routes": [{"target": str(subnet), "via": None}], "ipAssignmentPools": [pool_of(subnet)]})
	if not made or not made.get("id"):
		raise Stop("ZeroTier did not make the network: this version may have no controller.")
	try:
		join(system, made["id"])
	except Stop as error:
		raise Stop(f"The network is made, but this server is not in it: {error}") from None
	return made["id"]


# ---- a network run here, changed
def ipv4(value, what):
	try:
		return ipaddress.IPv4Address(str(value or "").strip())
	except ValueError:
		raise Stop(f"{what} is an address, such as 10.20.30.1.") from None


def host_in(value, subnet, what):
	"""An address a member can have in the range"""
	address = ipv4(value, what)
	if address not in subnet or address in (subnet[0], subnet[-1]):
		raise Stop(f"{address} is not an address in {subnet}.")
	return address


def moved(address, old, new):
	"""The address at the same place in another range; "" where that range is too small for it"""
	place = int(ipaddress.IPv4Address(address)) - int(old[0])
	return str(new[place]) if 0 < place < new.num_addresses - 1 else ""


def clean_routes(routes, subnet, here):
	"""Routes to other networks: [{target, via}], via an address in the range, or HERE for this server's"""
	if not isinstance(routes, list) or len(routes) > 32 or not all(isinstance(route, dict) for route in routes):
		raise Stop("Give the routes as a list of at most 32.")
	found = []
	for route in routes:
		try:
			target = ipaddress.IPv4Network(str(route.get("target") or "").strip())
		except ValueError:
			raise Stop("Give the network behind the route as an address range, such as 192.168.1.0/24.") from None
		if target.prefixlen and target.overlaps(subnet):
			raise Stop(f"{target} is the network's own range: a route goes to another network.")
		if route.get("via") == HERE and not here:
			raise Stop("This server is not in the network: add it first.")
		via = here if route.get("via") == HERE else str(host_in(route.get("via"), subnet, "What the route goes through"))
		if any(other["target"] == str(target) for other in found):
			raise Stop(f"There is a route to {target} already.")
		found.append({"target": str(target), "via": via})
	return found


def clean_pool(pool, subnet):
	"""Which of a range's addresses are given out: {start, end} as ZeroTier has it, or all of them"""
	if not pool:
		return pool_of(subnet)
	start, end = (host_in(pool.get(key), subnet, "The first and the last address given out") for key in ("start", "end"))
	if start > end:
		raise Stop("The first address given out comes after the last.")
	return {"ipRangeStart": str(start), "ipRangeEnd": str(end)}


def clean_addresses(addresses, subnet, others):
	"""A member's own addresses in the range, none of them another's. others: [(its name, its addresses)]"""
	chosen = list(dict.fromkeys(str(host_in(address, subnet, "The address")) for address in addresses))
	for name, taken in others:
		if set(chosen) & set(taken):
			raise Stop(f"{name} has that address already.")
	return chosen


def clean_dns(dns):
	dns = dns if isinstance(dns, dict) else {}
	servers, domain = dns.get("servers") or [], str(dns.get("domain") or "").strip().lower().rstrip(".")
	if not isinstance(servers, list) or len(servers) > 4:
		raise Stop("Give at most 4 DNS servers.")
	servers = [str(ipv4(server, "A DNS server")) for server in servers]
	if domain and not DOMAIN.fullmatch(domain):
		raise Stop("Give the DNS domain as a name, such as example.com.")
	# A client uses the servers for the domain's names alone
	if bool(servers) != bool(domain):
		raise Stop("DNS needs both a domain and a server: the members ask the server for that domain's names.")
	return {"domain": domain, "servers": servers}


def change(system, nwid, values):
	"""A network run here given another name, range, pool ({start, end}, None for all of the range), routes, DNS or
	broadcast; what is not named stays. In another range each member keeps its place: .26 is still .26"""
	network = host_network(system, nwid)
	nwid, sent, members = network["id"], {}, members_of(system, network["id"])
	me = call(system, "GET", "/status")["address"]
	if "name" in values:
		sent["name"] = clean_name(values["name"])
	old = network_of(own_range(network)) if own_range(network) else None
	subnet = private_subnet(values["subnet"]) if values.get("subnet") else old
	addresses = {}
	if subnet != old:
		free_range(system, subnet, but=nwid)
		for member in members:
			kept_ones = [address if not old or network_of(address).network_address not in old else moved(address, old, subnet) for address in member.get("ipAssignments") or []]
			addresses[member_id(member)] = [address for address in kept_ones if address]
	mine = next((addresses.get(me, member.get("ipAssignments") or []) for member in members if member_id(member) == me), [])
	here = next((address for address in mine if subnet and ":" not in address and ipaddress.ip_address(address) in subnet), "")
	routes = network.get("routes") or []
	through = [route for route in routes if route.get("via") and ":" not in route["target"]]
	if "routes" in values:
		if not subnet:
			raise Stop("Give the network an address range first.")
		through = clean_routes(values["routes"], subnet, here)
	elif subnet != old and old:
		for route in through:
			via = moved(route["via"], old, subnet) if ipaddress.ip_address(route["via"]) in old else route["via"]
			if not via:
				raise Stop(f"The route to {route['target']} goes through {route['via']}, which has no place in {subnet}: remove the route first.")
			if network_of(route["target"]).prefixlen and network_of(route["target"]).overlaps(subnet):
				raise Stop(f"The network has a route to {route['target']}: choose another range.")
		through = [{"target": route["target"], "via": moved(route["via"], old, subnet) if ipaddress.ip_address(route["via"]) in old else route["via"]} for route in through]
	if "routes" in values or subnet != old:
		# What Harbor does not show, such as IPv6, stays as it is
		others = [route for route in routes if ":" in route["target"] or not route.get("via") and route["target"] != str(old)]
		sent["routes"] = [{"target": str(subnet), "via": None}, *others, *through]
	if "pool" in values or subnet != old:
		pools = [pool for pool in network.get("ipAssignmentPools") or [] if ":" in pool["ipRangeStart"]]
		pool = values.get("pool")
		if pool and not subnet:
			raise Stop("Give the network an address range first.")
		if subnet:
			pools.append(clean_pool(pool, subnet))
		sent["ipAssignmentPools"] = pools
	if subnet != old:
		sent["v4AssignMode"] = {"zt": True}
	if "dns" in values:
		sent["dns"] = clean_dns(values["dns"])
	if "broadcast" in values:
		sent["enableBroadcast"] = bool(values["broadcast"])
	if not sent:
		raise Stop("Nothing to change.")
	if here and any(route["via"] == here for route in through):
		can_forward(system)
	call(system, "POST", f"/controller/network/{nwid}", sent)
	for node, kept_ones in addresses.items():
		call(system, "POST", f"/controller/network/{nwid}/member/{node}", {"ipAssignments": kept_ones})
	if subnet != old:
		# The service takes only the ranges it was told to: this server's new address waits as a network just joined
		state = load(system)
		if nwid in state["routes"]:
			state["pending"] = [*[item for item in state["pending"] if item != nwid], nwid]
			save(system, state)
			put_to_use(system, nwid)
	sync_forwards(system)


# ---- the routes through this server: its traffic passed on to the networks they go to
def forwards(system):
	"""[(a network's range, where its members go through this server)]"""
	me, found = (call(system, "GET", "/status") or {}).get("address", ""), []
	for network in hosted(system):
		subnet, through = own_range(network), [route for route in network.get("routes") or [] if route.get("via") and ":" not in route["target"]]
		mine = {address for member in members_of(system, network["id"]) if member_id(member) == me for address in member.get("ipAssignments") or []} if through else set()
		found += [(subnet, route["target"]) for route in through if subnet and route["via"] in mine]
	return sorted(found)


def can_forward(system):
	"""Refused where the server's firewall would stop the traffic: Harbor does not change another's rules"""
	policy = system.run("iptables", "-S", "FORWARD", check=False, capture=True)
	if policy.ok and "-P FORWARD DROP" in policy.stdout:
		raise Stop("This server's firewall stops all traffic passed on (ufw and Docker set it so): a route through it would not work.")
	if system.run("nft", "--version", check=False, capture=True).returncode == 127:
		raise Stop("A route through this server needs nftables: apt install nftables.")


def rules(pairs, guard):
	"""What nft loads. The members are seen with this server's address, so nothing there needs a way back to them. guard:
	forwarding is on for this alone, so nothing else goes in or out of ZeroTier's networks through the server"""
	lines = ["# Routes of ZeroTier networks through this server: written by VNS Harbor, not to be edited", "table ip harbor_zerotier", "delete table ip harbor_zerotier", "table ip harbor_zerotier {",
		"\tchain postrouting {", "\t\ttype nat hook postrouting priority srcnat; policy accept;",
		*(f'\t\tip saddr {subnet} ip daddr {target} oifname != "zt*" masquerade' for subnet, target in pairs), "\t}"]
	if guard:
		lines += ["\tchain forward {", "\t\ttype filter hook forward priority filter; policy accept;", "\t\tct state established,related accept",
			*(f'\t\tiifname "zt*" ip saddr {subnet} ip daddr {target} accept' for subnet, target in pairs), '\t\tiifname "zt*" drop', '\t\toifname "zt*" drop', "\t}"]
	return "\n".join([*lines, "}", ""])


def sync_forwards(system, pairs=None):
	"""The rules as the routes are now: loaded, and kept for the next boot; all of it gone with the last route"""
	pairs = forwards(system) if pairs is None else pairs
	path, unit, switch = system.path(RULES), system.path("/etc/systemd/system") / RULES_UNIT, system.path(FORWARD_SYSCTL)
	if not pairs:
		if not path.exists():
			return
		# Something else on the server may have come to need forwarding since: left on where there are such cards
		cards = system.output("ip", "-o", "link", check=False)
		if switch.exists() and not re.search(r"(?m)^\d+: (docker|br-|virbr|podman|cni|lxc|lxdbr|wg)", cards):
			system.run("sysctl", "-q", "-w", "net.ipv4.ip_forward=0", capture=True)
		switch.unlink(missing_ok=True)
		system.run("systemctl", "disable", RULES_UNIT, check=False, capture=True)
		system.run("nft", "delete", "table", "ip", "harbor_zerotier", check=False, capture=True)
		unit.unlink(missing_ok=True)
		path.unlink()
		system.run("systemctl", "daemon-reload", check=False, capture=True)
		return
	try:
		on = system.path(FORWARDING).read_text().strip() == "1"
	except OSError:
		on = False
	guard = switch.exists() or not on
	text = rules(pairs, guard)
	if path.exists() and path.read_text() == text and on:
		return
	for item in (path, unit, switch):
		item.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text)
	unit.write_text(f"[Unit]\nDescription=Routes of ZeroTier networks through this server (VNS Harbor)\nAfter=nftables.service\n\n"
		f"[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/sbin/nft -f {RULES}\n\n[Install]\nWantedBy=multi-user.target\n")
	# The rules before the switch: nothing is passed on that they would have stopped
	system.run("nft", "-f", path, capture=True)
	if guard:
		switch.write_text("# Routes of ZeroTier networks through this server (VNS Harbor)\nnet.ipv4.ip_forward = 1\n")
		system.run("sysctl", "-q", "-w", "net.ipv4.ip_forward=1", capture=True)
	system.run("systemctl", "daemon-reload", capture=True)
	system.run("systemctl", "enable", RULES_UNIT, capture=True)


def delete(system, nwid):
	network = host_network(system, nwid)
	nwid = network["id"]
	if any(route.get("via") for route in network.get("routes") or []):
		# Its routes go with it, also those through this server
		call(system, "POST", f"/controller/network/{nwid}", {"routes": [route for route in network["routes"] if not route.get("via")]})
	if any(joined["id"] == nwid for joined in call(system, "GET", "/network") or []):
		leave(system, nwid)
	call(system, "DELETE", f"/controller/network/{nwid}")
	sync_forwards(system)


def set_member(system, nwid, node, authorized=None, name=None, addresses=None):
	"""A member let in or shut out, named, or given addresses of its own ([] for one the network gives); one that has not
	asked yet is added"""
	network, node = host_network(system, nwid), node_id(node)
	nwid, routes = network["id"], None
	values = {}
	if authorized is not None:
		values["authorized"] = bool(authorized)
	if name is not None:
		values["name"] = clean_name(name)
	if addresses is not None:
		if not own_range(network):
			raise Stop("Give the network an address range first.")
		subnet, members = ipaddress.IPv4Network(own_range(network)), members_of(system, nwid)
		before = next((member.get("ipAssignments") or [] for member in members if member_id(member) == node), [])
		others = [member for member in members if member_id(member) != node]
		chosen = clean_addresses(addresses, subnet, [(member.get("name") or member_id(member), member.get("ipAssignments") or []) for member in others])
		if not chosen and node == call(system, "GET", "/status")["address"]:
			# This server keeps a known one: the first that is free
			chosen = [first_free(str(subnet), others)]
		# Its addresses outside the range, such as IPv6, stay
		values["ipAssignments"] = chosen + [address for address in before if ":" in address or ipaddress.ip_address(address) not in subnet]
		# The routes through it follow it to its new address
		gone = [address for address in before if address not in values["ipAssignments"]]
		if any(route.get("via") in gone for route in network.get("routes") or []):
			if not chosen:
				raise Stop("Routes go through this member: give it an address, or remove them first.")
			routes = [{**route, "via": chosen[0]} if route.get("via") in gone else route for route in network["routes"]]
	if not values:
		raise Stop("Nothing to change.")
	call(system, "POST", f"/controller/network/{nwid}/member/{node}", values)
	if routes:
		call(system, "POST", f"/controller/network/{nwid}", {"routes": routes})
		sync_forwards(system)


def remove_member(system, nwid, node):
	"""Shut out first: one only deleted comes back by itself while it is online. This server leaves instead"""
	if node_id(node) == call(system, "GET", "/status")["address"] and any(network["id"] == network_id(nwid) for network in call(system, "GET", "/network") or []):
		return leave(system, nwid)
	set_member(system, nwid, node, authorized=False)
	call(system, "DELETE", f"/controller/network/{network_id(nwid)}/member/{node_id(node)}")


def shown_member(member, peers):
	"""A peer is known to the service only while it was heard from in the last minutes (Topology::doPeriodicTasks): one
	without a path of its own is there too, through ZeroTier's relays"""
	node = member_id(member)
	peer = peers.get(node)
	path = next((item for item in (peer or {}).get("paths") or [] if item.get("active") and not item.get("expired")), None)
	version = str((peer or {}).get("version") or "")
	if not version or version.startswith("-1"):
		# As it said when it last asked for the network's setup
		parts = [member.get(key, -1) for key in ("vMajor", "vMinor", "vRev")]
		version = ".".join(map(str, parts)) if all(isinstance(part, int) and part >= 0 for part in parts) and any(parts) else ""
	return {"id": node, "name": member.get("name") or "", "authorized": bool(member.get("authorized")), "addresses": member.get("ipAssignments") or [],
		"online": peer is not None, "relayed": peer is not None and not path, "from": str((path or {}).get("address") or "").rsplit("/", 1)[0], "version": version}


def shown_network(network, members, here):
	"""A network run here, as Settings shows and changes it. here: this server's addresses in it"""
	subnet = own_range(network)
	pool = next((item for item in network.get("ipAssignmentPools") or [] if ":" not in item["ipRangeStart"]), None)
	dns = network.get("dns") if isinstance(network.get("dns"), dict) else {}
	return {"id": network["id"], "name": network.get("name") or "", "subnets": [route["target"] for route in network.get("routes") or [] if not route.get("via")],
		"subnet": subnet, "address": next((address for address in here if ":" not in address), ""),
		# None: all of the range is given out
		"pool": {"start": pool["ipRangeStart"], "end": pool["ipRangeEnd"]} if pool and subnet and pool != pool_of(ipaddress.IPv4Network(subnet)) else None,
		"routes": [{"target": route["target"], "via": route["via"], "here": route["via"] in here} for route in network.get("routes") or [] if route.get("via") and ":" not in route["target"]],
		"dns": {"domain": dns.get("domain") or "", "servers": dns.get("servers") or []}, "broadcast": network.get("enableBroadcast") is not False,
		"members": sorted(members, key=lambda member: (member["authorized"], member["name"].lower(), member["id"]))}


def suggested(system, taken):
	"""A range none of the server's networks have, for a new network"""
	for _ in range(200):
		subnet = ipaddress.ip_network(f"10.{random.randrange(16, 250)}.{random.randrange(1, 255)}.0/24")
		if not any(meets(subnet, net) for net in taken):
			return str(subnet)
	return ""


def kept(system):
	"""What its files say while it is stopped: its node ID, and the networks it is in"""
	home = system.path(HOME)
	try:
		address = (home / "identity.public").read_text().split(":")[0]
	except OSError:
		address = ""
	return {"address": address if NODE_ID.fullmatch(address) else "",
		"member_of": sorted(path.stem for path in (home / "networks.d").glob("*.conf") if re.fullmatch(r"[0-9a-f]{16}", path.stem))}


def status(system):
	"""What Settings shows"""
	if not installed(system):
		return {"installed": False}
	state = load(system)
	version = system.output("dpkg-query", "-W", "-f=${Version}", PACKAGE, check=False)
	found = {"installed": True, "version": version, "role": state["role"] or "client", "running": False, "online": False, **kept(system), "networks": [], "hosted": []}
	try:
		me = call(system, "GET", "/status") or {}
		joined = call(system, "GET", "/network") or []
		mine = hosted(system)
		peers = {peer.get("address"): peer for peer in call(system, "GET", "/peer") or []} if mine else {}
		members = {network["id"]: (call(system, "GET", f"/unstable/controller/network/{network['id']}/member") or {}).get("data") or [] for network in mine}
	except NotAnswering:
		return found
	own = own_networks(system)
	found.update(running=True, online=bool(me.get("online")), address=me.get("address", ""), member_of=[network["id"] for network in joined])
	# Set up by hand before Harbor, with networks of its own
	found["role"] = state["role"] or ("server" if mine else "client")
	for network in joined:
		waits = network["id"] in state["pending"]
		choice = state["routes"].get(network["id"], "")
		dns = network.get("dns") if isinstance(network.get("dns"), dict) else {}
		dns = {"domain": dns.get("domain") or "", "servers": dns.get("servers") or []}
		conflict = wanted(network, choice, own)[1] if waits and network.get("status") == "OK" else ""
		found["networks"].append({"id": network["id"], "name": network.get("name") or "", "status": network.get("status") or "", "device": network.get("portDeviceName") or "",
			"addresses": network.get("assignedAddresses") or [], "routes": [route["target"] for route in network.get("routes") or [] if route.get("via")],
			"pending": waits, "conflict": conflict, "mac": network.get("mac") or "", "type": str(network.get("type") or "").lower(), "mtu": network.get("mtu") or 0,
			"dns": dns, **shown_joined(system, network, choice, state["extras"].get(network["id"], ()), waits)})
	for network in mine:
		shown = [shown_member(member, peers) for member in members[network["id"]]]
		for member in shown:
			# This server in its own network is no peer of itself
			if member["id"] == found["address"]:
				member.update(here=True, online=network["id"] in found["member_of"], relayed=False, version=version)
		here = next((member["addresses"] for member in shown if member.get("here") and member["online"]), [])
		found["hosted"].append(shown_network(network, shown, here))
	taken = [net for net, _ in own] + [net for net in (network_of(route.get("target")) for network in joined + mine for route in network.get("routes") or []) if net]
	found["suggested"] = suggested(system, taken)
	# What a route through this server would go to
	found["own"] = [str(net) for net, _ in own if net.version == 4]
	return found


# ---- installed, changed and removed: tasks with their steps
def codename(system):
	text = system.path("/etc/os-release").read_text()
	return (re.findall(r"(?m)^VERSION_CODENAME=\"?([a-z]+)", text) or [""])[0]


def install(system, role):
	if role not in ROLES:
		raise Stop("Set the server up as a client or as a network server.")
	suite = (SERVER_SUITES if role == "server" else CLIENT_SUITES).get(codename(system))
	if not suite:
		raise Stop("Harbor sets ZeroTier up on Ubuntu 22.04, 24.04 and 26.04.")
	state = load(system)
	here = installed(system)
	if here and role == "client":
		try:
			mine = hosted(system)
		except NotAnswering:
			# What it runs cannot be seen, and would be lost to its members
			if state["role"] == "server":
				raise Stop("Start ZeroTier first, so Harbor can see whether it runs any networks.") from None
			mine = []
		if mine:
			raise Stop(f"This server runs {len(mine)} network{'' if len(mine) == 1 else 's'}: delete {'it' if len(mine) == 1 else 'them'} first.")
	if here and role == "server" and state["role"] != "server":
		try:
			joined, mine = [network["id"] for network in call(system, "GET", "/network") or []], hosted(system)
		except NotAnswering:
			joined, mine = kept(system)["member_of"], []
		# One set up by hand that runs networks already is a server in all but name
		if joined and not mine:
			raise Stop(f"This server is in {len(joined)} network{'' if len(joined) == 1 else 's'}: leave {'it' if len(joined) == 1 else 'them'} first.")
	what = f"Install ZeroTier {SERVER_VERSION}" if role == "server" else "Install ZeroTier"
	system.plan(["Add ZeroTier's repository", what, "Start ZeroTier"])
	system.step("Add ZeroTier's repository")
	system.path(THEIR_LISTING).unlink(missing_ok=True)
	for path in (KEYRING, LISTING, PIN):
		system.path(path).parent.mkdir(parents=True, exist_ok=True)
	shutil.copyfile(KEY, system.path(KEYRING))
	system.path(KEYRING).chmod(0o644)
	system.path(LISTING).write_text(f"deb [signed-by={KEYRING}] {REPOSITORY}/{suite} {suite} main\n")
	if role == "server":
		# Held there, also when the server's updates are installed
		system.path(PIN).write_text(f"# A network server: later versions' controller needs a paid licence in a company (VNS Harbor)\nPackage: {PACKAGE}\nPin: version {SERVER_VERSION}*\nPin-Priority: 1001\n")
	else:
		system.path(PIN).unlink(missing_ok=True)
	system.run("apt-get", "update")
	system.step(what)
	system.run("apt-get", "install", "-y", "--allow-downgrades", f"{PACKAGE}={SERVER_VERSION}" if role == "server" else PACKAGE, env={"DEBIAN_FRONTEND": "noninteractive"})
	system.step("Start ZeroTier")
	system.run("systemctl", "enable", "--now", PACKAGE)
	me = wait_until_up(system)
	state["role"] = role
	save(system, state)
	if role == "server":
		# Its networks and their routes from before, where it was only removed
		sync_forwards(system)
	system.say(f"ZeroTier {me.get('version', '')} runs here as {'a network server' if role == 'server' else 'a client'}. This server's node ID is {me.get('address', '')}.")


def turn(system, on):
	if not installed(system):
		raise Stop("ZeroTier is not installed.")
	what = "Start ZeroTier" if on else "Stop ZeroTier"
	system.plan([what])
	system.step(what)
	system.run("systemctl", "enable" if on else "disable", "--now", PACKAGE)
	if on:
		wait_until_up(system)
	system.say("ZeroTier runs." if on else "ZeroTier is stopped: this server is out of its networks until it is started again.")


def remove(system, delete_data=False):
	"""The package gone; its identity and networks stay unless they are to go, so it is the same node when installed again"""
	if not installed(system):
		raise Stop("ZeroTier is not installed.")
	steps = ["Remove ZeroTier", *(["Delete its identity and networks"] if delete_data else [])]
	system.plan(steps)
	system.step(steps[0])
	system.run("apt-get", "purge", "-y", PACKAGE, env={"DEBIAN_FRONTEND": "noninteractive"})
	sync_forwards(system, [])
	for path in (LISTING, PIN, KEYRING):
		system.path(path).unlink(missing_ok=True)
	if delete_data:
		system.step(steps[1])
		shutil.rmtree(system.path(HOME), ignore_errors=True)
		system.path(STATE).unlink(missing_ok=True)
	system.say("ZeroTier is removed" + (", with its identity and networks." if delete_data else ". Its identity and networks are kept for when it is installed again."))
