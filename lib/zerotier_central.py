"""ZeroTier Central, where networks not run on a server of one's own are kept: made, changed and deleted from Harbor, and
their members seen, let in, named and removed (Settings, Software, ZeroTier).

There are two, each with its own accounts, tokens and API: the new Central (central.zerotier.com, a service account's
token, API v2) and Legacy Central (my.zerotier.com, a user's token, API v1). Either or both can be connected. The tokens
are kept as Harbor's other secrets (/etc/harbor/secrets/zerotier.json, root only) and never sent to a page. What the two
answer is made alike here, so the page knows one kind of network and member.
"""
import datetime
import ipaddress
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

SETTINGS = Path("/etc/harbor/secrets/zerotier.json")
EDITIONS = {
	"new": {"name": "New Central", "api": "https://central.zerotier.com/api/v2", "scheme": "Bearer"},
	"legacy": {"name": "Legacy Central", "api": "https://api.zerotier.com/api/v1", "scheme": "token"},
}
TOKEN = re.compile(r"[\x21-\x7e]{16,4096}")
# A member checks in with its controller every minute or two
ONLINE_MS = 5 * 60 * 1000


class CentralError(Exception):
	"""Central said no, or was not reached: its message, for the admin to show"""

	def __init__(self, message, code=0):
		super().__init__(message)
		self.code = code


def load(path=SETTINGS):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return {edition: item for edition, item in found.items() if edition in EDITIONS and isinstance(item, dict) and item.get("token")} if isinstance(found, dict) else {}


def save(settings, path=SETTINGS):
	path = Path(path)
	if not settings:
		path.unlink(missing_ok=True)
		return
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(settings, stream)
	os.replace(temporary, path)


def validate(data):
	token = str((data or {}).get("token") or "").strip()
	if not TOKEN.fullmatch(token):
		raise ValueError("Paste the API token from ZeroTier Central.")
	return token


def call(edition, token, method, endpoint, body=None, opener=None):
	"""One call to a Central: what it answered, or a CentralError with what it said"""
	central = EDITIONS[edition]
	headers = {"Authorization": f"{central['scheme']} {token}", "Accept": "application/json", "User-Agent": "Harbor"}
	if body is not None:
		headers["Content-Type"] = "application/json"
	request = urllib.request.Request(central["api"] + endpoint, method=method, headers=headers, data=None if body is None else json.dumps(body).encode())
	try:
		with (opener or urllib.request.urlopen)(request, timeout=20) as response:
			text = response.read().decode()
	except urllib.error.HTTPError as error:
		said = {401: "the API token was not taken", 403: "the API token may not do that", 404: "there is no such network or member", 429: "too many calls: try again in a minute"}.get(error.code, "")
		raise CentralError(f"{central['name']} answered {error.code}" + (f": {said}." if said else "."), error.code) from None
	except (OSError, ValueError) as error:
		raise CentralError(f"{central['name']} was not reached: {error}") from None
	try:
		return json.loads(text) if text.strip() else {}
	except ValueError:
		raise CentralError(f"{central['name']} answered something that is not JSON.") from None


def networks(edition, token, opener=None):
	"""Its networks, by name: [{id, name, group, subnets, members, waiting}]"""
	if edition == "legacy":
		found = [{"id": item["id"], "name": (item.get("config") or {}).get("name") or "", "group": "",
			"subnets": [route["target"] for route in (item.get("config") or {}).get("routes") or [] if route.get("target") and not route.get("via")],
			"members": item.get("authorizedMemberCount") or 0, "waiting": max(0, (item.get("totalMemberCount") or 0) - (item.get("authorizedMemberCount") or 0))}
			for item in call(edition, token, "GET", "/network", opener=opener) or [] if item.get("id")]
	else:
		found = [{"id": item["id"], "name": item.get("name") or "", "group": item.get("networkGroupName") or "", "subnets": [],
			"members": (item.get("stats") or {}).get("authorizedDevices") or 0, "waiting": (item.get("stats") or {}).get("notAuthorizedDevices") or 0}
			for item in (call(edition, token, "GET", "/network?stats=true", opener=opener) or {}).get("items") or [] if item.get("id")]
	return sorted(found, key=lambda item: (item["name"].lower(), item["id"]))


def groups(token, opener=None):
	"""The network groups of the new Central, where a network is made in one: [{id, name}]"""
	found = (call("new", token, "GET", "/network-group", opener=opener) or {}).get("items") or []
	return sorted(({"id": item["id"], "name": item.get("name") or item["id"]} for item in found if item.get("id")), key=lambda item: item["name"].lower())


def own_range(config):
	"""The IPv4 range a network's members have their addresses in: the first route that goes nowhere else"""
	targets = [route.get("target") or "" for route in config.get("routes") or [] if not route.get("via")]
	return config.get("v4Subnet") or next((target for target in targets if target and ":" not in target), "")


# What each calls the addresses given out; Legacy's has IPv6's among them
POOLS = {"legacy": "ipAssignmentPools", "new": "v4IpAssignmentPools"}


def with_range(edition, config, subnet):
	"""What of a network's setup is another when its range is: its own route and the addresses given out in it. Its routes
	to other networks, and what it gives out outside the old range, stay"""
	new, old = ipaddress.ip_network(subnet), own_range(config)
	pools = POOLS[edition]

	def in_old(pool):
		try:
			return bool(old) and ipaddress.ip_address(pool["ipRangeStart"]) in ipaddress.ip_network(old, strict=False)
		except (KeyError, ValueError):
			return False

	return {
		"routes": [{"target": subnet, "via": None}, *(route for route in config.get("routes") or [] if route.get("via") or route.get("target") not in (old, subnet))],
		pools: [{"ipRangeStart": str(new[1]), "ipRangeEnd": str(new[-2])}, *(pool for pool in config.get(pools) or [] if not in_old(pool))],
		**({"v4AssignMode": {"zt": True}} if edition == "legacy" else {"v4AssignmentMode": {"zt": True}, "v4Subnet": subnet}),
	}


def network(edition, token, nwid, opener=None):
	"""One network, as it is changed: {name, subnet, pool, dns, broadcast, routes}; pool None: all of the range is given out"""
	item = call(edition, token, "GET", f"/network/{nwid}", opener=opener)
	config = item.get("config") or {}
	subnet, dns = own_range(config), config.get("dns") or {}
	pool = next((pool for pool in config.get(POOLS[edition]) or [] if ":" not in (pool.get("ipRangeStart") or ":")), None)
	whole = ipaddress.ip_network(subnet, strict=False) if subnet else None
	if pool and whole and (pool["ipRangeStart"], pool["ipRangeEnd"]) == (str(whole[1]), str(whole[-2])):
		pool = None
	return {"name": (config if edition == "legacy" else item).get("name") or "", "subnet": subnet, "pool": {"start": pool["ipRangeStart"], "end": pool["ipRangeEnd"]} if pool else None,
		"dns": {"domain": dns.get("domain") or "", "servers": dns.get("servers") or []}, "broadcast": config.get("enableBroadcast") is not False, "routes": far_routes(config)}


def create_network(edition, token, name, subnet, group="", opener=None):
	"""A private network whose members get their addresses from the range. Its ID"""
	config = {"private": True, **with_range(edition, {}, subnet)}
	if edition == "legacy":
		made = call(edition, token, "POST", "/network", {"config": {"name": name, **config}}, opener=opener)
	else:
		made = call(edition, token, "POST", f"/network-group/{group}/network", {"name": name, "config": config}, opener=opener)
	if not made.get("id"):
		raise CentralError(f"{EDITIONS[edition]['name']} did not say that the network was made.")
	# One made without what it was given gets it now
	if own_range(made.get("config") or {}) != subnet:
		change_network(edition, token, made["id"], name, subnet, opener=opener)
	return made["id"]


def change_network(edition, token, nwid, name=None, subnet=None, pool=None, dns=None, broadcast=None, opener=None):
	"""A network named, or given another range, pool ({ipRangeStart, ipRangeEnd}), DNS or broadcast. The rest of its setup is kept: Legacy Central is sent all of it again, as
	it does not say what becomes of what is left out; the new one changes only what it is sent"""
	config = call(edition, token, "GET", f"/network/{nwid}", opener=opener).get("config") or {}
	changed = with_range(edition, config, subnet) if subnet and subnet != own_range(config) else {}
	if pool:
		changed[POOLS[edition]] = [pool, *(item for item in config.get(POOLS[edition]) or [] if ":" in (item.get("ipRangeStart") or ""))]
	if dns is not None:
		changed["dns"] = dns
	if broadcast is not None:
		changed["enableBroadcast"] = broadcast
	if edition == "legacy":
		if not config:
			raise CentralError("Legacy Central did not say how the network is set up: nothing was changed.")
		body = {"config": {**config, **changed, **({"name": name} if name else {})}}
	else:
		body = {**({"name": name} if name else {}), **({"config": changed} if changed else {})}
	call(edition, token, "POST", f"/network/{nwid}", body, opener=opener)


def far_routes(config):
	"""Its routes to other networks, as the page shows and changes them: [{target, via}]. IPv6 is left out"""
	return [{"target": route["target"], "via": route["via"]} for route in config.get("routes") or [] if route.get("via") and ":" not in (route.get("target") or ":")]


def routes(edition, token, nwid, opener=None):
	return far_routes(call(edition, token, "GET", f"/network/{nwid}", opener=opener).get("config") or {})


def set_routes(edition, token, nwid, was, wanted, clean, opener=None):
	"""A network's routes to other networks changed from was, as the page had them, to wanted; the rest of its setup is
	kept. clean(routes, range) checks the new ones: one that is there already may be one Harbor would not make"""
	config = call(edition, token, "GET", f"/network/{nwid}", opener=opener).get("config") or {}
	subnet, now = own_range(config), far_routes(config)
	if not subnet:
		raise CentralError(f"{EDITIONS[edition]['name']} did not say which range the network has: nothing was changed.")
	if now != was:
		raise CentralError("The network's routes were changed elsewhere meanwhile: nothing was changed. Open the page again.")
	new = [route for route in wanted if route not in now]
	cleaned = iter(clean(new, subnet))
	chosen = [route if route in now else next(cleaned) for route in wanted]
	targets = [route["target"] for route in chosen]
	if len(set(targets)) < len(targets):
		raise CentralError("There is a route to that network already.")
	kept = [route for route in config.get("routes") or [] if {"target": route.get("target"), "via": route.get("via")} not in now]
	changed = {"routes": [*kept, *chosen]}
	call(edition, token, "POST", f"/network/{nwid}", {"config": {**config, **changed} if edition == "legacy" else changed}, opener=opener)
	return chosen


def delete_network(edition, token, nwid, opener=None):
	call(edition, token, "DELETE", f"/network/{nwid}", opener=opener)


def milliseconds(value):
	"""A time as the new Central writes it (an ISO date, or milliseconds as text), as milliseconds; 0 for none"""
	text = str(value or "")
	if text.isdigit():
		return int(text)
	try:
		# Python 3.10 reads neither Z nor more than six digits of a second
		when = datetime.datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", lambda match: match.group(1).ljust(7, "0"), text).replace("Z", "+00:00"))
	except ValueError:
		return 0
	return int((when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)).timestamp() * 1000)


def system(item):
	"""What it runs and what it is, as both Centrals say it; "unknown" says nothing"""
	said = {key: str(item.get(key) or "") for key in ("os", "arch")}
	return {**{key: "" if value == "unknown" else value for key, value in said.items()}, "note": item.get("description") or ""}


def shown_member(edition, item, now=None):
	now = int(time.time() * 1000) if now is None else now
	if edition == "legacy":
		config = item.get("config") or {}
		seen = item.get("lastSeen") or item.get("lastOnline") or 0
		return {"id": item.get("nodeId") or "", "name": item.get("name") or "", "authorized": bool(config.get("authorized")), "addresses": config.get("ipAssignments") or [],
			"seen": seen, "online": bool(seen) and now - seen < ONLINE_MS, "from": item.get("physicalAddress") or "", "version": item.get("clientVersion") or "", **system(item)}
	# The time it was last seen, for each address it was seen from
	seen = max((milliseconds(value) for value in (item.get("lastSeen") or {}).values()), default=0)
	return {"id": item.get("deviceId") or "", "name": item.get("name") or "", "authorized": item.get("status") == "authorized",
		"addresses": [*(item.get("ipv4Assignments") or []), *(item.get("ipv6Assignments") or [])], "seen": seen, "online": bool(seen) and now - seen < ONLINE_MS,
		"from": item.get("lastSeenIp") or "", "version": item.get("agentVersion") or "", **system(item)}


def members(edition, token, network, opener=None):
	"""Those waiting to be let in first, then by name"""
	found = [shown_member(edition, item) for item in call(edition, token, "GET", f"/network/{network}/member", opener=opener) or []]
	return sorted((item for item in found if item["id"]), key=lambda item: (item["authorized"], item["name"].lower(), item["id"]))


def set_member(edition, token, network, node, authorized=None, name=None, addresses=None, opener=None):
	"""A member let in or shut out, named, or given all its addresses ([]: the network gives it one); one that has not asked
	yet is added"""
	path = f"/network/{network}/member/{node}"
	if edition == "legacy":
		config = {**({"authorized": authorized} if authorized is not None else {}), **({"ipAssignments": addresses} if addresses is not None else {})}
		body = {**({"config": config} if config else {}), **({"name": name} if name is not None else {})}
		call(edition, token, "POST", path, body, opener=opener)
		return
	if authorized is not None:
		action = f"{path}/{'authorize' if authorized else 'de-authorize'}"
		try:
			call(edition, token, "POST", action, opener=opener)
		except CentralError as error:
			if error.code != 404 or not authorized:
				raise
			call(edition, token, "POST", f"/network/{network}/member", [{"deviceId": node, **({"name": name} if name else {})}], opener=opener)
			call(edition, token, "POST", action, opener=opener)
	changed = {**({"name": name} if name is not None else {}), **({"ipv4Assignments": [address for address in addresses if ":" not in address]} if addresses is not None else {})}
	if changed:
		call(edition, token, "POST", path, changed, opener=opener)


def remove_member(edition, token, network, node, opener=None):
	try:
		if edition == "legacy":
			call(edition, token, "DELETE", f"/network/{network}/member/{node}", opener=opener)
		else:
			call(edition, token, "DELETE", f"/network/{network}/member", [{"deviceId": node}], opener=opener)
	except CentralError as error:
		# Not a member any more: what was asked for
		if error.code != 404:
			raise
