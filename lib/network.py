"""The networks this Harbor's servers are on, and what each address in them is used by (Settings, Network).

Kept in the admin's data (network.json), on any Harbor that is not a member of a master (a member's network is its
master's): each network with its name, VLAN, prefix and gateway, and the addresses written in by hand (a firewall, a
node's iDRAC, an old server), with what a public address forwards to, and ranges set aside (DHCP's, say). The servers Harbor knows (this one and those in
Servers) are put on their addresses by themselves. What is left in a network is free, and the first free one is offered.

{"networks": [{"id", "name", "cidr", "vlan", "gateway", "note"}],
 "addresses": [{"ip", "name", "note", "ports", "forward"}, {"ip", "last", "name", "note"} (a range)]}
(A "wan" kept before 1.0.240 is left as it is, and no longer said.)

A public address may be written in more than once, a line each thing it forwards: each to its own internal address,
on ports none of the others has (80,443 to the web server, 8110 to a Proxmox node's). An address is found by its ip,
what it forwards to and its ports (two may forward to the same internal address, on other ports).
"""
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor

NAME = re.compile(r"[^\x00-\x1f]{1,60}")
PORTS = re.compile(r"\d{1,5}(?:-\d{1,5})?(?:\s*,\s*\d{1,5}(?:-\d{1,5})?)*")
NOTE_MAX = 300


def load(path):
	try:
		with open(path, encoding="utf-8") as stream:
			found = json.load(stream)
	except (OSError, ValueError):
		found = {}
	found = found if isinstance(found, dict) else {}
	return {"networks": [item for item in found.get("networks") or [] if isinstance(item, dict)],
			"addresses": [item for item in found.get("addresses") or [] if isinstance(item, dict)]}


def save(path, store):
	temporary = path + ".tmp"
	with open(temporary, "w", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(store, stream, indent=2)
		stream.write("\n")
	os.replace(temporary, path)


def _text(data, key, pattern=None, limit=NOTE_MAX, what=""):
	value = data.get(key)
	value = "" if value is None else value
	if not isinstance(value, str):
		raise ValueError(f"Invalid {what or key}")
	value = value.strip()
	if value and (len(value) > limit or (pattern and not pattern.fullmatch(value)) or any(ord(char) < 32 for char in value)):
		raise ValueError(f"Invalid {what or key}")
	return value


# Internal: the private ranges (RFC 1918), shared address space (CGNAT), loopback and link-local; any other is public
INTERNAL = [ipaddress.ip_network(item) for item in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16")]


# The routers a public network's forwards are shown for
ROUTERS = ("mikrotik", "unifi")


def internal(address):
	address = ipaddress.ip_address(address)
	return any(address in item for item in INTERNAL)


def network_of(cidr):
	"""A network as typed (10.10.10.0/24, or an address in it with its prefix), or a ValueError that says why"""
	try:
		network = ipaddress.ip_network((cidr or "").strip(), strict=False)
	except ValueError:
		raise ValueError("Type the network with its prefix, such as 192.0.2.0/24, or one address as 192.0.2.15/32") from None
	if network.version != 4:
		raise ValueError("Only IPv4 networks are kept here")
	if network.prefixlen < 16:
		raise ValueError("A network of at most 65,536 addresses (a /16 or smaller)")
	return network


def address_of(value):
	try:
		address = ipaddress.ip_address((value or "").strip())
	except ValueError:
		raise ValueError("Type an IPv4 address, such as 192.0.2.15") from None
	if address.version != 4:
		raise ValueError("Only IPv4 addresses are kept here")
	return address


def span_of(value):
	"""An address, or a range as typed (192.0.2.100-199, or 192.0.2.100-192.0.2.199): (first, last or None)"""
	text = (value or "").strip() if isinstance(value, str) else ""
	match = re.fullmatch(r"(\S+?)\s*[-–]\s*(\S+)", text)
	if not match:
		return address_of(text), None
	first = address_of(match.group(1))
	end = match.group(2)
	if re.fullmatch(r"\d{1,3}", end):
		end = ".".join(str(first).split(".")[:3] + [end])
	try:
		last = address_of(end)
	except ValueError:
		raise ValueError("Type a range as its first address and its last, such as 192.0.2.100-199") from None
	if int(last) <= int(first):
		raise ValueError("A range ends after it starts, such as 192.0.2.100-199")
	return first, last


def edit_network(store, data, network_id=None):
	"""A network added, or changed: its name, VLAN (none, or 1-4094), prefix and gateway (in it), no network overlapping
	another. Its id"""
	if not isinstance(data, dict):
		raise ValueError("Expected a network")
	name = _text(data, "name", NAME, 60, "name")
	if not name:
		raise ValueError("Give the network a name, such as LAN or DMZ")
	network = network_of(data.get("cidr"))
	vlan = data.get("vlan")
	if vlan in ("", None):
		vlan = None
	elif isinstance(vlan, bool) or not isinstance(vlan, (int, str)) or not str(vlan).isdigit() or not 1 <= int(vlan) <= 4094:
		raise ValueError("A VLAN is a number from 1 to 4094, or none")
	else:
		vlan = int(vlan)
	gateway = _text(data, "gateway", what="gateway")
	if gateway:
		# One address (a /32 from the provider, say) has its gateway in the provider's network, outside it
		if address_of(gateway) not in network and network.prefixlen < 31:
			raise ValueError(f"The gateway {gateway} is not in {network}")
		gateway = str(address_of(gateway))
	# The router its public addresses are forwarded on: what Network shows for a forward (a MikroTik script, or the
	# fields of UniFi's Port Forwarding)
	router = data.get("router") or next((item.get("router") for item in store["networks"] if network_id and item.get("id") == network_id), None) or "mikrotik"
	if router not in ROUTERS:
		raise ValueError("The router is MikroTik or UniFi")
	others = [item for item in store["networks"] if item.get("id") != network_id]
	if network_id and len(others) == len(store["networks"]):
		raise ValueError("Unknown network")
	for item in others:
		if network.overlaps(ipaddress.ip_network(item["cidr"])):
			raise ValueError(f"{network} overlaps {item['name']} ({item['cidr']})")
		if item["name"].lower() == name.lower():
			raise ValueError(f"There is a network named {item['name']} already")
	# Changed so that an address a public one forwards to falls out of it: not while that one points there
	before = next((item for item in store["networks"] if item.get("id") == network_id), None)
	if before:
		lost = [item for item in forwarded_into(store, before["cidr"]) if ipaddress.ip_address(item["forward"]) not in network]
		if lost:
			raise _held(lost, f"{network} would leave out an address a public one forwards to")
	fields = {"id": network_id or secrets.token_hex(6), "name": name, "cidr": str(network), "vlan": vlan,
			  "gateway": gateway, "router": router, "note": _text(data, "note", what="note")}
	store["networks"] = [fields if item.get("id") == network_id else item for item in store["networks"]] if network_id else store["networks"] + [fields]
	return fields["id"]


def forwarded_into(store, network):
	"""The public addresses (written in elsewhere) that forward into a network: while there are, it stays"""
	network = ipaddress.ip_network(network)
	return [item for item in store["addresses"] if item.get("forward") and ipaddress.ip_address(item["forward"]) in network
			and ipaddress.ip_address(item["ip"]) not in network]


def _held(sources, what):
	said = ", ".join(f"{item['ip']} ({item['name']})" for item in sources[:3]) + (", …" if len(sources) > 3 else "")
	return ValueError(f"{what}: {said} forward{'s' if len(sources) == 1 else ''} into it. Change {'that' if len(sources) == 1 else 'those'} first")


def remove_network(store, network_id):
	"""A network forgotten, and what was written in for its addresses with it; not one a public address forwards into"""
	found = next((item for item in store["networks"] if item.get("id") == network_id), None)
	if not found:
		raise ValueError("Unknown network")
	network = ipaddress.ip_network(found["cidr"])
	sources = forwarded_into(store, network)
	if sources:
		raise _held(sources, f"{found['name']} stays while a public address points into it")
	store["networks"] = [item for item in store["networks"] if item is not found]
	store["addresses"] = [item for item in store["addresses"] if ipaddress.ip_address(item["ip"]) not in network]
	return found


def containing(store, address):
	address = ipaddress.ip_address(address)
	return next((item for item in store["networks"] if address in ipaddress.ip_network(item["cidr"])), None)


def _ports(text):
	"""The ports a list says, as (first, last) spans; none said is every port"""
	if not text:
		return [(1, 65535)]
	return [(int(part.split("-")[0]), int(part.split("-")[-1])) for part in text.split(",")]


def _overlap(one, other):
	return any(a <= d and c <= b for a, b in _ports(one) for c, d in _ports(other))


def _find(store, ip, forward=None, ports=None):
	"""The address written in as ip (or the range from it); a public one written in more than once, the one forwarding
	there on those ports, where they are said"""
	said = lambda value: None if value is None else re.sub(r"\s+", "", str(value))
	forward, ports = said(forward), said(ports)
	return next((item for item in store["addresses"] if item["ip"] == ip and (item.get("last") or (
		(forward is None or (item.get("forward") or "") == forward) and (ports is None or (item.get("ports") or "") == ports)))), None)


def edit_address(store, data, original="", known=None):
	"""An address written in, or changed: in one of the networks, not its network or broadcast address, not written in
	twice. A public one may say the internal address and ports it forwards to. Or a range set aside (DHCP's,
	say): in one network, over no other range, with what it is for and a note. What it is used by may be left out where
	Harbor finds it (known: known_servers): a server it knows on the address, or on the one it forwards to"""
	if not isinstance(data, dict):
		raise ValueError("Expected an address")
	address, last = span_of(data.get("ip"))
	network = containing(store, address)
	if not network:
		raise ValueError(f"{address} is in none of the networks: add its network first")
	net = ipaddress.ip_network(network["cidr"])
	for end in (address, last) if last else (address,):
		if net.prefixlen < 31 and end in (net.network_address, net.broadcast_address):
			raise ValueError(f"{end} is the {'network' if end == net.network_address else 'broadcast'} address of {network['name']}")
	if last and last not in net:
		raise ValueError(f"A range is in one network: {last} is not in {network['name']} ({network['cidr']})")
	name = _text(data, "name", NAME, 60, "name")
	nameless = ValueError("Say what the address is used by, such as Firewall or iDRAC node 01")
	if not name and last:
		raise nameless
	# The one changed: by its address and, a public one written in more than once, what it forwarded to
	before = None
	if original:
		original = str(address_of(original))
		before = _find(store, original, data.get("original_forward"), data.get("original_ports"))
		if not before:
			raise ValueError("Unknown address")
	others = [item for item in store["addresses"] if item is not before]
	# An internal address a public one forwards to is kept on that one: it says what it is
	source = next((item for item in others if item.get("forward") == str(address)), None)
	if source and str(address) != original and not last:
		raise ValueError(f"{address} is kept on {source['ip']} ({source['name']}), which forwards to it: change it there")
	if last:
		if any(_text(data, key, what=key) for key in ("ports", "forward")):
			raise ValueError("A range keeps what it is for and a note: write its addresses in one by one for more")
		if any(item["ip"] == str(address) and not item.get("last") for item in others):
			raise ValueError(f"{address} is written in already")
		other = next((item for item in others if item.get("last")
					  and int(address) <= int(ipaddress.ip_address(item["last"])) and int(ipaddress.ip_address(item["ip"])) <= int(last)), None)
		if other:
			raise ValueError(f"{other['ip']}-{other['last'].split('.')[-1]} ({other['name']}) is set aside in that range already")
		fields = {"ip": str(address), "last": str(last), "name": name, "note": _text(data, "note", what="note")}
		kept = others
		store["addresses"] = sorted(kept + [fields], key=lambda item: ipaddress.ip_address(item["ip"]))
		return f"{fields['ip']}-{last}"
	forward = _text(data, "forward", what="address it forwards to")
	if forward:
		target = address_of(forward)
		if not internal(target):
			raise ValueError("A public address forwards to an internal one, such as 192.168.1.10")
		forward = str(target)
	if not name and not (known or {}).get(str(address)) and not (forward and (known or {}).get(forward)):
		raise nameless
	fields = {"ip": str(address), "name": name, "note": _text(data, "note", what="note"),
			  "ports": re.sub(r"\s+", "", _text(data, "ports", PORTS, 200, "ports")), "forward": forward}
	if fields["ports"] and any(not 1 <= int(port) <= 65535 for port in re.split(r"[,-]", fields["ports"])):
		raise ValueError("A port is a number from 1 to 65535")
	if internal(address) and fields["forward"]:
		raise ValueError("Only a public address forwards to another")
	# Written in already: once more only as another forward of a public address, on ports none of its others has
	same = [item for item in others if item["ip"] == str(address) and not item.get("last")]
	if same:
		if not forward or any(not item.get("forward") for item in same):
			raise ValueError(f"{address} is written in already: a public address is written in again only for another forward, each with its own ports")
		clash = next((item for item in same if _overlap(item.get("ports", ""), fields["ports"])), None)
		if clash:
			raise ValueError(f"{address} forwards {'every port' if not clash.get('ports') else 'port ' + clash['ports'].replace(',', ', ')} to {clash['forward']} already: give this forward other ports")
	kept = others
	# Used by the gateway: it is the network's gateway, and kept as an address only when more is said of it
	if name and name.casefold() == "gateway":
		network["gateway"] = fields["ip"]
		if not any(fields[key] for key in ("note", "ports", "forward")):
			store["addresses"] = kept
			return fields["ip"]
	store["addresses"] = sorted(kept + [fields], key=lambda item: ipaddress.ip_address(item["ip"]))
	return fields["ip"]


def remove_address(store, ip, forward=None, ports=None):
	"""An address forgotten; a public one written in more than once, the one forwarding there on those ports"""
	found = _find(store, str(address_of(ip)), forward, ports)
	if not found:
		raise ValueError("Unknown address")
	store["addresses"] = [item for item in store["addresses"] if item is not found]


def known_servers(servers, own_name="", own_addresses=(), own_public="", resolve=None):
	"""The addresses the servers Harbor knows are on: {ip: [{name, source, public?}]}. This server by its own addresses
	(and the public one it is reached at), each Linux server in Servers by its host and its public address, a Windows
	server by its share's host. A host kept as a name (prod-01, as Servers keeps one added by its name) is looked up
	with resolve, where one is given: it was left out, so the server was not found on its address"""
	found = {}

	def put(ip, item):
		try:
			ip = str(ipaddress.ip_address(ip))
		except ValueError:
			ip = resolve(ip) if resolve and ip else ""
			if not ip:
				return
		if not any(other["name"] == item["name"] for other in found.get(ip, [])):
			found.setdefault(ip, []).append(item)
	for ip in own_addresses:
		put(ip, {"name": own_name or "This server", "source": "this"})
	if own_public:
		put(own_public, {"name": own_name or "This server", "source": "this", "public": True})
	for name, entry in sorted((servers or {}).items()):
		if not isinstance(entry, dict):
			continue
		if entry.get("kind") == "windows":
			match = re.match(r"//([^/]+)/", entry.get("share") or "")
			if match:
				put(match.group(1), {"name": name, "source": "servers", "windows": True})
			continue
		# Its host too where it is a name (mailserver.example.com for one Servers calls mail): an address written in by that
		# name is that server
		host = entry.get("host") or ""
		named = {"host": host} if host and not re.fullmatch(r"[0-9.]+|[0-9a-fA-F:]+", host) else {}
		put(host, {"name": name, "source": "servers", **named})
		if entry.get("public"):
			put(entry["public"], {"name": name, "source": "servers", "public": True, **named})
	return found


def _ranges(addresses):
	"""Consecutive addresses as (first, last) pairs"""
	found = []
	for address in addresses:
		if found and int(address) == int(found[-1][1]) + 1:
			found[-1][1] = address
		else:
			found.append([address, address])
	return [(str(first), str(last)) for first, last in found]


def overview(store, known=None):
	"""Each network with its addresses: what each is used by (written in, a server Harbor knows, or both), its gateway,
	network and broadcast addresses; how many are used and free, the first free one, and the free ranges"""
	known = known or {}
	written = {}
	for item in store["addresses"]:
		if not item.get("last"):
			written.setdefault(item["ip"], []).append(item)
	spans = [item for item in store["addresses"] if item.get("last")]
	# What a public address forwards to, said on the internal address too
	forwarded = {}
	for item in store["addresses"]:
		if item.get("forward"):
			forwarded.setdefault(item["forward"], []).append({"ip": item["ip"], "name": item.get("name", ""), "ports": item.get("ports", ""),
															  "note": item.get("note", "")})
	result = []
	# The public networks first, then the internal ones, each by its address: so the page and the export say them
	order = lambda item: (internal(ipaddress.ip_network(item["cidr"]).network_address), ipaddress.ip_network(item["cidr"]))
	for network in sorted(store["networks"], key=order):
		net = ipaddress.ip_network(network["cidr"])
		hosts = list(net.hosts()) if net.prefixlen < 31 else list(net)
		# Its ranges set aside: not free, said as one line each; an address in one that is used is said as used
		ranges = [{"ip": item["ip"], "last": item["last"], "role": "reserved", "written": item,
				   "count": int(ipaddress.ip_address(item["last"])) - int(ipaddress.ip_address(item["ip"])) + 1}
				  for item in spans if ipaddress.ip_address(item["ip"]) in net]
		aside = {number: span for span in ranges for number in range(int(ipaddress.ip_address(span["ip"])), int(ipaddress.ip_address(span["last"])) + 1)}
		used, free, reserved = [], [], 0
		used_count = 0
		for address in hosts:
			ip = str(address)
			role = "gateway" if ip == network.get("gateway") else ""
			# A line each time it is written in (a public one once each thing it forwards), else one
			entries = sorted(written.get(ip, []), key=lambda item: _ports(item.get("ports", ""))[0]) or [None]
			if entries[0] or known.get(ip) or role or forwarded.get(ip):
				# The gateway is in every network: not counted as used (nor free)
				used_count += 0 if role else 1
				for entry in entries:
					servers = known.get(ip, [])
					# A public address that forwards in is answered by what it forwards to: a server only seen from outside
					# at it (its NAT's address, as it goes out) is not on it
					if entry and entry.get("forward"):
						inside = {server["name"] for server in known.get(entry["forward"], [])}
						servers = [server for server in servers if not server.get("public") or server["name"] in inside]
					# Used also when a public address forwards to it: by what that one is written in as
					used.append({"ip": ip, "written": entry, "servers": servers, "role": role,
								 "forwarded_from": forwarded.get(ip, []), "public": not internal(address),
								 # What it forwards to, as Harbor knows it: its name where none is written in
								 "forward_servers": known.get(entry.get("forward") or "", []) if entry else []})
			elif int(address) in aside:
				reserved += 1
			else:
				free.append(address)
		# A network with no gateway: its first address offered as it, as most gateways are, while nothing is on it
		suggested = ""
		if not network.get("gateway") and net.prefixlen < 31 and hosts and hosts[0] in free:
			suggested = str(hosts[0])
		# Every address in its place: the network and broadcast addresses, the used ones, a range set aside as one line,
		# and the free ones in a row as one line (its first, last and how many)
		by_ip = {}
		for item in used:
			by_ip.setdefault(item["ip"], []).append(item)
		listed, said = [], set()
		if net.prefixlen < 31:
			listed.append({"ip": str(net.network_address), "role": "network"})
		for address in hosts:
			ip = str(address)
			span = aside.get(int(address))
			if ip in by_ip:
				listed.extend(by_ip[ip])
			elif span:
				if span["ip"] not in said:
					said.add(span["ip"])
					listed.append(span)
			elif ip == suggested:
				listed.append({"ip": ip, "role": "suggested"})
			elif listed and listed[-1].get("free") and int(ipaddress.ip_address(listed[-1]["last"])) + 1 == int(address):
				listed[-1]["last"] = ip
				listed[-1]["count"] += 1
			else:
				listed.append({"ip": ip, "last": ip, "free": True, "count": 1})
		if net.prefixlen < 31:
			listed.append({"ip": str(net.broadcast_address), "role": "broadcast"})
		result.append({**network, "public": not internal(net.network_address), "netmask": str(net.netmask), "size": len(hosts), "used": used, "used_count": used_count,
					   "free_count": len(free), "forwarded_into": [item["ip"] for item in forwarded_into(store, net)], "reserved": ranges, "reserved_count": reserved, "suggested_gateway": suggested,
					   "next_free": next((str(address) for address in free if str(address) != suggested), str(free[0]) if free else ""), "free_ranges": _ranges(free),
					   "listed": listed})
	# What Harbor knows that is in none of the networks: said, so a network can be added for it
	inside = lambda ip: any(ipaddress.ip_address(ip) in ipaddress.ip_network(item["cidr"]) for item in store["networks"])
	# and the internal addresses a public one forwards to, in none of them (its network removed, or never added)
	strays = {ip: {"ip": ip, "servers": items, "forwarded_from": forwarded.get(ip, [])} for ip, items in known.items() if not inside(ip)}
	for ip, sources in forwarded.items():
		if not inside(ip):
			strays.setdefault(ip, {"ip": ip, "servers": [], "forwarded_from": sources})
	outside = sorted(strays.values(), key=lambda item: ipaddress.ip_address(item["ip"]))
	return {"networks": result, "outside": outside}


def with_private(store, known, private):
	"""The page's answer with ZeroTier's and NetBird's networks, as their accounts say them: [{id, name, cidr, kind, where,
	members: [{name, address, ...}]}]. One written in here as a network too is that one, its members on its addresses; an
	address in one is in a network, never among those outside"""
	known = {ip: list(items) for ip, items in (known or {}).items()}
	written = {item["cidr"] for item in store["networks"]}
	for network in private:
		if network["cidr"] in written:
			for member in network["members"]:
				if member["address"] and not known.get(member["address"]):
					known[member["address"]] = [{"name": member["name"], "source": "private", "kind": network["kind"]}]
	answer = overview(store, known)
	own = [network for network in private if network["cidr"] not in written]
	ranges = [ipaddress.ip_network(network["cidr"]) for network in own if network["cidr"]]
	answer["outside"] = [item for item in answer["outside"] if not any(ipaddress.ip_address(item["ip"]) in net for net in ranges)]
	return {**answer, "private": own}


def markdown(store, known=None, title="Network"):
	"""The networks and their used addresses as a Markdown table per network: a copy kept outside Harbor, for when the
	servers it runs on are down"""
	found = overview(store, known)
	lines = [f"# {title}", ""]
	for network in found["networks"]:
		vlan = f" · VLAN {network['vlan']}" if network.get("vlan") else ""
		lines += [f"## {network['name']} · {network['cidr']} · {network['netmask']}{vlan}", ""]
		if network.get("gateway"):
			lines += [f"Gateway {network['gateway']}", ""]
		lines += ["| Address | Used by | Forwards to | Ports | Note |", "| --- | --- | --- | --- | --- |"]
		for item in sorted(network["used"] + network["reserved"], key=lambda item: ipaddress.ip_address(item["ip"])):
			written = item.get("written") or {}
			if item["role"] == "reserved":
				cell = lambda text: str(text or "").replace("|", "\\|")
				lines.append(f"| {item['ip']}-{item['last']} | {cell(written.get('name'))} (set aside) |  |  | {cell(written.get('note'))} |")
				continue
			names = [written.get("name", "")] + [server["name"] for server in item["servers"] if server["name"] != written.get("name")]
			if item["role"] == "gateway" and not any(names):
				names = ["Gateway"]
			if not any(names):
				names = [server["name"] for server in item.get("forward_servers") or []]
			if not any(names):
				names = [source["name"] for source in item.get("forwarded_from") or []]
			forwards = written.get("forward", "")
			cell = lambda text: str(text or "").replace("|", "\\|")
			# Nothing written in here: the note of the public address that forwards to it
			note = written.get("note") or "; ".join(source["note"] for source in item.get("forwarded_from") or [] if source.get("note"))
			lines.append(f"| {item['ip']} | {cell(', '.join(name for name in names if name))} | {cell(forwards)} "
						 f"| {cell(written.get('ports'))} | {cell(note)} |")
		lines += ["", f"{network['used_count']} used, {network['free_count']} free" + (f", {network['reserved_count']} set aside" if network["reserved_count"] else "") + (f": the first {network['next_free']}" if network["next_free"] else ""), ""]
	return "\n".join(lines)


def list_prefix(network):
	"""A network's name as MikroTik's address lists say it: VLAN3 as VLAN-3, DMZ as DMZ"""
	match = re.fullmatch(r"([A-Za-z]+)[ -]?(\d+)", network["name"])
	return f"{match.group(1).upper()}-{match.group(2)}" if match else re.sub(r"\s+", "-", network["name"]).upper()


def wan_prefix(network, address):
	"""A public address's list on MikroTik, by its network's name, so two public networks never give the same one:
	ADEODC-0 for the first after the gateway of AdeoDC, ADEODC-1 for the next; ADEODC alone without a gateway"""
	if not network:
		return "WAN"
	prefix = list_prefix(network)
	gateway = network.get("gateway")
	# None, or outside it (one address, its gateway the provider's): nothing to count from
	if not gateway or ipaddress.ip_address(gateway) not in ipaddress.ip_network(network["cidr"]):
		return prefix
	number = int(ipaddress.ip_address(address)) - int(ipaddress.ip_address(gateway)) - 1
	return f"{prefix}-{number}" if number >= 0 else prefix


def _quoted(text):
	return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def _forward(store, ip, forward, ports, known, named):
	"""A forward as written in, the public network and internal one it goes between, and what it is used by"""
	written = _find(store, str(address_of(ip)), forward, ports)
	if not written or not written.get("forward"):
		raise ValueError("Unknown forward")
	public = containing(store, ipaddress.ip_address(written["ip"]))
	inside = containing(store, ipaddress.ip_address(written["forward"]))
	if not inside:
		raise ValueError(f"{written['forward']} is in none of the networks: add its network first")
	servers = (known or {}).get(written["forward"]) or (known or {}).get(written["ip"]) or []
	name = written.get("name") or (servers[0]["name"] if len(servers) == 1 else "")
	if not name:
		raise ValueError(f"Say what {written['ip']} is used by first: {named}")
	return written, public, inside, name


def router_of(store, ip):
	"""The router a public address's forwards are on, as its network says: MikroTik unless it says UniFi"""
	network = containing(store, address_of(ip))
	return (network or {}).get("router") or "mikrotik"


def unifi(store, ip, forward, ports="", known=None):
	"""A forward of a public address as the fields of a Port Forwarding rule in UniFi Network (Settings, Routing, Port
	Forwarding), to type in there: UniFi keeps its own rules, so there is no script, and it makes the loopback itself.
	[(field, value)]"""
	written, public, inside, name = _forward(store, ip, forward, ports, known, "the rule is named after it")
	ports = written.get("ports") or ""
	return [("Name", name), ("Interface", f"The WAN {written['ip']} is on"), ("From", "Any"),
			("Port", ports or "1-65535"), ("Forward IP", written["forward"]), ("Forward Port", ports or "1-65535"),
			("Protocol", "TCP" if ports else "Both")]


def mikrotik(store, ip, forward, ports="", known=None):
	"""A forward of a public address as a RouterOS script, to paste into the MikroTik's terminal in safe mode: Harbor runs
	nothing there. Its address lists as the router has them (VLAN-3 -> LINUX-02, ADEODC-7 -> LINUX-02; a public
	address in a list of its own already, WAN-7 -> LINUX-02 or ADEODC-7 -> LINUX-02, keeps it), a 1:1 src-nat out on the public address when it forwards to this one
	server alone, VLAN loopback (masquerade) so the servers in its own network reach it on its public address, and dst-nat of its
	ports. Each step is skipped where it is there already, so it can be pasted again"""
	written, public, inside, name = _forward(store, ip, forward, ports, known, "its lists on MikroTik are named after it")
	label = re.sub(r"\s+", "-", name.strip()).upper()
	inner = list_prefix(inside)
	inner_list = f"{inner} -> {label}"
	wan_prefix_ = wan_prefix(public, written["ip"])
	wan_list = f"{wan_prefix_} -> {label}"
	# The list the address is in already: the router's old WAN ones, or one by its network's name
	wan_match = "^WAN" if wan_prefix_.split("-")[0] == "WAN" else "^(WAN|" + re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", list_prefix(public)) + ")"
	# Its own public address: every forward from it goes to this server, so the server goes out on it too
	own = all(item.get("forward") == written["forward"] for item in store["addresses"] if item["ip"] == written["ip"] and not item.get("last"))
	ports = written.get("ports") or ""
	q = _quoted
	lines = [
		f"# {name}: {written['ip']} to {written['forward']} ({inner})" + (f", ports {ports}" if ports else ", every port"),
		"# Safe mode first (Ctrl+X), paste it all, check it, then Ctrl+X again to keep it. Pasted again, it adds nothing twice.",
		"{",
		"/ip firewall address-list",
		"# Its network's list (VLAN loopback is from it), and the server in its own",
		f":if ([:len [find where list={q(inner)}]] = 0) do={{ add list={q(inner)} address={inside['cidr']} }}",
		f":if ([:len [find where list={q(inner_list)}]] = 0) do={{ add list={q(inner_list)} address={written['forward']} }}",
		"# The public address: its list kept where it has one already with a name (WAN-4 alone gets its name)",
		f":local wanlist {q(wan_list)}",
		f":local wan [find where address={q(written['ip'])} and list~{q(wan_match)}]",
		":if ([:len $wan] = 0) do={ add list=$wanlist address=" + written["ip"] + " } else={",
		"	:local had [get ($wan->0) list]",
		"	:if ([:typeof [:find $had \" -> \"]] = \"num\") do={ :set wanlist $had } else={ set ($wan->0) list=$wanlist }",
		"}",
		"/ip firewall nat",
		"# New srcnat rules before Everything out on WAN, as the others are",
		":local out [find where chain=srcnat and action=masquerade and out-interface-list=WAN]",
	]
	def srcnat(match, rule):
		return [f":if ([:len [find where {match}]] = 0) do={{",
				f"	:if ([:len $out] > 0) do={{ add {rule} place-before=($out->0) }} else={{ add {rule} }}", "}"]
	if own:
		lines += ["# 1 <> 1: the server goes out on its public address"]
		first = ":local loop [find where chain=srcnat and action=masquerade and dst-address-list~\" -> \"]"
		rule = f"chain=srcnat action=src-nat src-address-list={q(inner_list)} to-addresses={written['ip']}"
		lines += [first, f":if ([:len [find where chain=srcnat and action=src-nat and src-address-list={q(inner_list)}]] = 0) do={{",
				  f"	:if ([:len $loop] > 0) do={{ add {rule} place-before=($loop->0) }} else={{ :if ([:len $out] > 0) do={{ add {rule} place-before=($out->0) }} else={{ add {rule} }} }}", "}"]
	# Only from its own network: from another, the answer goes back through the router anyway, and the server sees who
	# asked (the mail server relays for the VLANs by their own addresses)
	lines += ["# VLAN loopback: the servers in its own network reach it on its public address"]
	lines += srcnat(f"chain=srcnat and action=masquerade and src-address-list={q(inner)} and dst-address-list={q(inner_list)}",
					f"chain=srcnat action=masquerade src-address-list={q(inner)} dst-address-list={q(inner_list)}")
	lines += ["# Its ports forwarded to the server"]
	if not ports or set(ports.split(",")) - {"80", "443"}:
		lines += ["# Open to everyone: add src-address-list= to this rule to let only some in (HOME, say)"]
	port_rule = f" protocol=tcp dst-port={ports}" if ports else ""
	port_match = f" and protocol=tcp and dst-port={q(ports)}" if ports else ""
	lines += [f":if ([:len [find where chain=dstnat and action=dst-nat and dst-address-list=$wanlist{port_match}]] = 0) do={{ add chain=dstnat action=dst-nat dst-address-list=$wanlist{port_rule} to-addresses={written['forward']} }}",
			  "}"]
	return "\n".join(lines) + "\n"


def address_use(store, address, known=None):
	"""An address as New VM is about to give it: the network it is in (its name, VLAN, gateway and first free address, as
	kept here) and what uses it already (written in, set aside, a server Harbor knows, or its gateway)"""
	ip = str(address_of(address))
	network = containing(store, ip)
	if not network:
		return {"network": None, "used_by": ""}
	found = next((item for item in overview(store, known)["networks"] if item["cidr"] == network["cidr"]), None) or {}
	names = []
	for item in found.get("used", []):
		if item["ip"] != ip:
			continue
		if item["role"] == "gateway":
			names.append("the gateway")
		names += [server["name"] for server in item["servers"]]
		if item.get("written") and item["written"].get("name"):
			names.append(item["written"]["name"])
	set_aside = next((span for span in found.get("reserved", [])
		if int(ipaddress.ip_address(span["ip"])) <= int(ipaddress.ip_address(ip)) <= int(ipaddress.ip_address(span["last"]))), None)
	if not names and set_aside:
		names.append(f"set aside ({set_aside['written'].get('name') or 'a range'})")
	return {"network": {key: network.get(key, "") for key in ("name", "cidr", "vlan", "gateway")} | {"next_free": found.get("next_free", "")},
		"used_by": ", ".join(dict.fromkeys(name for name in names if name))}


# Ports a machine is likely to listen on, or to refuse at: a refusal is an answer too (the machine is there)
ANSWER_PORTS = (22, 80, 443, 445, 3389, 8006)


def answers(address, timeout=1.0):
	"""Whether anything answers at an address: a ping, or a port that is open or refuses. Not answering is no proof it
	is free (a firewall may keep it quiet)"""
	ip = str(address_of(address))
	try:
		if subprocess.run(["ping", "-c", "1", "-W", str(max(1, int(timeout))), ip], capture_output=True, timeout=timeout + 2).returncode == 0:
			return True
	except (OSError, subprocess.SubprocessError):
		pass

	def knock(port):
		try:
			with socket.create_connection((ip, port), timeout=timeout):
				return True
		except ConnectionRefusedError:
			return True
		except OSError:
			return False
	with ThreadPoolExecutor(max_workers=len(ANSWER_PORTS)) as executor:
		return any(executor.map(knock, ANSWER_PORTS))
