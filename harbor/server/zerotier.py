"""ZeroTier on this server (Settings, Software, ZeroTier; harbor server zerotier): installed as a client that joins
networks, or as a network server, whose own controller runs networks here with no ZeroTier Central.

Two versions of the one package, zerotier-one. A client gets the newest. A network server gets 1.14.2, held there: the
controller of 1.16 and later may be used commercially only with a paid licence, while 1.14.2's allowed use within a
company, and became the Apache License 2.0 on 2026-01-01 (LICENSE.txt at that tag). The repository's signing key comes
with Harbor (templates/apt/zerotier.asc), so an install trusts nothing fetched along the way.

A network says which addresses and routes its members take. One with a route to this server's own network could cut the
server off, so a network joined here is given nothing until it has been looked at (settle): then the addresses of the
network itself, and its routes to other networks only when they were asked for."""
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
	return {"role": found.get("role", ""), "routes": dict(found.get("routes") or {}), "pending": list(found.get("pending") or [])}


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
	routes = [(network_of(route.get("target")), bool(route.get("via"))) for route in network.get("routes") or []]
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


def write_settings(system, nwid, allowed):
	"""The network's settings file, which the service reads as it starts: the networks allowed, or none"""
	folder = system.path(HOME) / "networks.d"
	owner = system.path(HOME).stat()
	folder.mkdir(exist_ok=True)
	path = folder / f"{nwid}.local.conf"
	path.write_text(f"allowManaged={','.join(allowed) or '0'}\nallowGlobal=0\nallowDefault=0\nallowDNS=0\n")
	# The service runs as a user of its own, and writes the file itself when a setting is changed
	for item in (folder, path):
		if (item.stat().st_uid, item.stat().st_gid) != (owner.st_uid, owner.st_gid):
			os.chown(item, owner.st_uid, owner.st_gid)


def settle(system):
	"""The networks joined here that have let this server in since: looked at, and put to use where they do no harm.
	The IDs of those put to use"""
	state = load(system)
	if not state["pending"]:
		return []
	own = own_networks(system)
	joined = {network["id"]: network for network in call(system, "GET", "/network") or []}
	ready = []
	for nwid in state["pending"]:
		if joined.get(nwid, {}).get("status") != "OK":
			continue
		allowed, conflict = wanted(joined[nwid], state["routes"].get(nwid, "own"), own)
		if allowed and not conflict:
			write_settings(system, nwid, allowed)
			ready.append(nwid)
	if ready:
		# The service reads the list of networks allowed only as it starts: its API knows on and off alone
		system.run("systemctl", "restart", PACKAGE, capture=True)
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
	state["pending"] = [*[item for item in state["pending"] if item != nwid], nwid]
	save(system, state)
	# Before it is joined: the service reads the file as the network's card is made
	write_settings(system, nwid, [])
	call(system, "POST", f"/network/{nwid}", {"allowManaged": False, "allowGlobal": False, "allowDefault": False, "allowDNS": False})
	me = (call(system, "GET", "/status") or {}).get("address", "")
	if me and nwid.startswith(me) and call(system, "GET", f"/controller/network/{nwid}"):
		# A network of this server's own lets it in by itself
		from harbor.server.apache import own_name
		call(system, "POST", f"/controller/network/{nwid}/member/{me}", {"authorized": True, "name": own_name(system).split(".")[0]})
	for _ in range(6):
		system.sleep(1)
		if any(network["id"] == nwid and network.get("status") == "OK" for network in call(system, "GET", "/network") or []):
			settle(system)
			break


def leave(system, nwid):
	nwid = network_id(nwid)
	call(system, "DELETE", f"/network/{nwid}")
	(system.path(HOME) / "networks.d" / f"{nwid}.local.conf").unlink(missing_ok=True)
	state = load(system)
	state["routes"].pop(nwid, None)
	state["pending"] = [item for item in state["pending"] if item != nwid]
	save(system, state)


# ---- the networks this server runs
def hosted(system):
	"""The networks of this server's own controller, as it has them; [] where it has none"""
	return (call(system, "GET", "/unstable/controller/network") or {}).get("data") or []


def host_network(system, nwid):
	found = call(system, "GET", f"/controller/network/{network_id(nwid)}")
	if not found:
		raise Stop(f"This server runs no network {nwid}.")
	return found


def private_subnet(value):
	try:
		subnet = ipaddress.IPv4Network(str(value or "").strip())
	except ValueError:
		raise Stop("Give the network as an address range, such as 10.20.30.0/24.") from None
	if not subnet.is_private or not 8 <= subnet.prefixlen <= 29:
		raise Stop("Use a private range between /8 and /29, such as 10.20.30.0/24.")
	return subnet


def create(system, name, subnet):
	"""A network made here, private: each member is let in by hand. Its ID"""
	name, subnet = clean_name(name), private_subnet(subnet)
	if load(system)["role"] != "server":
		raise Stop("This server is a client: set it up as a network server first.")
	for net, card in own_networks(system):
		if meets(net, subnet):
			raise Stop(f"{subnet} is this server's own network ({card}) already: choose another range.")
	for network in hosted(system):
		if any(meets(target, subnet) for target in (network_of(route.get("target")) for route in network.get("routes") or []) if target):
			raise Stop(f"{subnet} is used by the network {network.get('name') or network['id']} already: choose another range.")
	me = call(system, "GET", "/status")["address"]
	made = call(system, "POST", f"/controller/network/{me}______", {"name": name, "private": True, "v4AssignMode": {"zt": True},
		"routes": [{"target": str(subnet), "via": None}], "ipAssignmentPools": [{"ipRangeStart": str(subnet[1]), "ipRangeEnd": str(subnet[-2])}]})
	if not made or not made.get("id"):
		raise Stop("ZeroTier did not make the network: this version may have no controller.")
	return made["id"]


def rename(system, nwid, name):
	name = clean_name(name)
	call(system, "POST", f"/controller/network/{host_network(system, nwid)['id']}", {"name": name})


def delete(system, nwid):
	nwid = host_network(system, nwid)["id"]
	if any(network["id"] == nwid for network in call(system, "GET", "/network") or []):
		leave(system, nwid)
	call(system, "DELETE", f"/controller/network/{nwid}")


def set_member(system, nwid, node, authorized=None, name=None):
	"""A member let in or shut out, or named; one that has not asked yet is added"""
	nwid, node = host_network(system, nwid)["id"], node_id(node)
	values = {}
	if authorized is not None:
		values["authorized"] = bool(authorized)
	if name is not None:
		values["name"] = clean_name(name)
	if not values:
		raise Stop("Nothing to change.")
	call(system, "POST", f"/controller/network/{nwid}/member/{node}", values)


def remove_member(system, nwid, node):
	"""Shut out first: one only deleted comes back by itself while it is online"""
	set_member(system, nwid, node, authorized=False)
	call(system, "DELETE", f"/controller/network/{network_id(nwid)}/member/{node_id(node)}")


def shown_member(member, peers):
	node = member.get("id") or member.get("address") or ""
	peer = peers.get(node) or {}
	path = next((item for item in peer.get("paths") or [] if item.get("active") and not item.get("expired")), None)
	version = str(peer.get("version") or "")
	return {"id": node, "name": member.get("name") or "", "authorized": bool(member.get("authorized")), "addresses": member.get("ipAssignments") or [],
		"online": bool(path), "from": str((path or {}).get("address") or "").rsplit("/", 1)[0], "version": "" if version.startswith("-1") else version}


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
		conflict = wanted(network, choice, own)[1] if waits and network.get("status") == "OK" else ""
		found["networks"].append({"id": network["id"], "name": network.get("name") or "", "status": network.get("status") or "", "device": network.get("portDeviceName") or "",
			"addresses": network.get("assignedAddresses") or [], "routes": [route["target"] for route in network.get("routes") or [] if route.get("via")],
			"choice": choice, "pending": waits, "conflict": conflict})
	for network in mine:
		shown = [shown_member(member, peers) for member in members[network["id"]]]
		for member in shown:
			# This server in its own network is no peer of itself
			if member["id"] == found["address"]:
				member.update(here=True, online=True, version=version)
		found["hosted"].append({"id": network["id"], "name": network.get("name") or "", "subnets": [route["target"] for route in network.get("routes") or [] if not route.get("via")],
			"members": sorted(shown, key=lambda member: (member["authorized"], member["name"].lower(), member["id"]))})
	taken = [net for net, _ in own] + [net for net in (network_of(route.get("target")) for network in joined + mine for route in network.get("routes") or []) if net]
	found["suggested"] = suggested(system, taken)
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
	for path in (LISTING, PIN, KEYRING):
		system.path(path).unlink(missing_ok=True)
	if delete_data:
		system.step(steps[1])
		shutil.rmtree(system.path(HOME), ignore_errors=True)
		system.path(STATE).unlink(missing_ok=True)
	system.say("ZeroTier is removed" + (", with its identity and networks." if delete_data else ". Its identity and networks are kept for when it is installed again."))
