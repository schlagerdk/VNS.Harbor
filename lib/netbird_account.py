"""The NetBird account servers are put in from Harbor (Settings, Software, NetBird): its peers seen, named and removed,
and a setup key made for each server that joins, so none is copied by hand. NetBird's own (https://api.netbird.io) or a
NetBird server of one's own: the same API, with an access token of a user or a service user there.

Kept as Harbor's other secrets (/etc/harbor/secrets/netbird.json, root only), and never sent to a page.
"""
import ipaddress
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

SETTINGS = Path("/etc/harbor/secrets/netbird.json")
CLOUD = "https://api.netbird.io"
TOKEN = re.compile(r"[\x21-\x7e]{16,4096}")
# The least NetBird takes; the key works once, whatever is left of the day
KEY_SECONDS = 86400


class NetbirdError(Exception):
	"""NetBird said no, or was not reached: its message, for the admin to show"""


def load(path=SETTINGS):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) and found.get("token") and found.get("url") else {}


def save(settings, path=SETTINGS):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(settings, stream)
	os.replace(temporary, path)


def remove(path=SETTINGS):
	Path(path).unlink(missing_ok=True)


def validate(data, current=None):
	"""{url, token}; an empty token keeps the one saved, for the same address alone"""
	data, current = data or {}, current or {}
	url = str(data.get("url") or "").strip().rstrip("/") or CLOUD
	if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?", url):
		raise ValueError("Give the NetBird server's address as https://netbird.example.com.")
	token = str(data.get("token") or "").strip() or (current.get("token", "") if current.get("url") == url else "")
	if not TOKEN.fullmatch(token):
		raise ValueError("Paste an access token from NetBird.")
	return {"url": url, "token": token}


class SameServer(urllib.request.HTTPRedirectHandler):
	"""The token is for the server given: never sent on to another one"""

	def redirect_request(self, *args):
		return None


def call(settings, method, endpoint, body=None, opener=None):
	headers = {"Authorization": f"Token {settings['token']}", "Accept": "application/json", "User-Agent": "Harbor"}
	if body is not None:
		headers["Content-Type"] = "application/json"
	request = urllib.request.Request(settings["url"] + endpoint, method=method, headers=headers, data=None if body is None else json.dumps(body).encode())
	try:
		with (opener or urllib.request.build_opener(SameServer).open)(request, timeout=20) as response:
			text = response.read().decode()
	except urllib.error.HTTPError as error:
		said = {401: "the access token was not taken", 403: "the access token may not do that", 404: "it is not there", 429: "too many calls: try again in a minute"}.get(error.code, "")
		raise NetbirdError(f"NetBird answered {error.code}" + (f": {said}." if said else ".")) from None
	except (OSError, ValueError) as error:
		raise NetbirdError(f"NetBird was not reached: {error}") from None
	try:
		return json.loads(text) if text.strip() else {}
	except ValueError:
		raise NetbirdError("NetBird answered something that is not JSON.") from None


def peers(settings, opener=None):
	"""The account's servers and computers, by name"""
	found = [{"id": str(item["id"]), "name": item.get("name") or item.get("hostname") or "", "address": item.get("ip") or "", "connected": bool(item.get("connected")),
		"os": item.get("os") or "", "version": item.get("version") or "", "from": item.get("connection_ip") or "", "seen": item.get("last_seen") or "", "waiting": bool(item.get("approval_required")),
		"groups": [group.get("name") for group in item.get("groups") or [] if group.get("name") and group.get("name") != "All"]}
		for item in call(settings, "GET", "/api/peers", opener=opener) or [] if item.get("id")]
	return sorted(found, key=lambda item: (not item["waiting"], item["name"].lower(), item["id"]))


def network(settings, found, opener=None):
	"""The account's range: as it says itself, else the /16 its peers are in, which is what NetBird gives an account"""
	try:
		accounts = call(settings, "GET", "/api/accounts", opener=opener) or []
		said = (accounts[0].get("settings") or {}).get("network_range") if accounts else ""
		if said:
			return str(ipaddress.ip_network(said, strict=False))
	except (NetbirdError, ValueError):
		pass
	address = next((peer["address"] for peer in found if peer["address"]), "")
	return str(ipaddress.ip_network(f"{address}/16", strict=False)) if address else ""


def _peer(node):
	return "/api/peers/" + urllib.parse.quote(node, safe="")


def set_peer(settings, node, name=None, approve=False, opener=None):
	"""A peer named or approved; what NetBird asks for with it stays as it is"""
	now = call(settings, "GET", _peer(node), opener=opener)
	body = {"name": name or now.get("name") or "", **{key: bool(now.get(key)) for key in ("ssh_enabled", "login_expiration_enabled", "inactivity_expiration_enabled")}}
	if approve:
		body["approval_required"] = False
	call(settings, "PUT", _peer(node), body, opener=opener)


def remove_peer(settings, node, opener=None):
	call(settings, "DELETE", _peer(node), opener=opener)


def new_key(settings, name, opener=None):
	"""A setup key that puts one server in the account, and then no more"""
	made = call(settings, "POST", "/api/setup-keys", {"name": f"Harbor: {name}", "type": "one-off", "expires_in": KEY_SECONDS, "auto_groups": [], "usage_limit": 1}, opener=opener)
	if not made.get("key"):
		raise NetbirdError("NetBird made no setup key.")
	return made["key"]
