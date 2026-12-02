"""Simply.com, the registrar (reseller) Danish domains are bought through: a domain whose DNS is kept there moved to
Cloudflare by Harbor, with nothing left for the user to do at Simply.com.

The account is kept as Harbor's other secrets (/etc/harbor/secrets/simply.json, root only): an API key from Simply.com's
control panel (Account, API keys), sent as a Bearer token to its API version 2 (https://api.simply.com/2/). Never sent
to a page: the admin shows only that there is one.

A move (move_to_cloudflare) is done in the order that keeps the domain found all the way: the records Simply.com has
that Cloudflare has not are made in Cloudflare first, DNSSEC is taken off at the registry (a DS record of Simply.com's
key would make the domain fail once Cloudflare answers), then the name servers are set to Cloudflare's.
"""
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

SETTINGS = Path("/etc/harbor/secrets/simply.json")
API = "https://api.simply.com/2"
KEY = re.compile(r"[A-Za-z0-9_\-.]{16,200}")
# Simply.com's own name servers: a domain with these keeps its DNS at Simply.com
NAME_SERVERS = re.compile(r"(?:^|\.)simply\.com\.?$", re.I)
# Made in Cloudflare as Simply.com has them; the rest are said to be left out
COPIED = ("A", "AAAA", "CNAME", "ALIAS", "MX", "TXT", "SPF", "NS", "SRV", "CAA")
# Cloudflare's TTLs (lib/cloudflare.py TTLS): Simply.com's taken to the nearest one at or above it
TTLS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 18000, 43200, 86400)


class SimplyError(Exception):
	"""Simply.com said no, or was not reached: its message, for the admin to show"""


def load(path=SETTINGS):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) and found.get("key") else {}


def shown(settings):
	"""What a page may know of the account: whether there is one, never its key"""
	return {"configured": bool(settings)}


def validate(data, current=None):
	"""{key}; an empty key keeps the one saved"""
	current = current or {}
	key = str((data or {}).get("key") or "").strip() or current.get("key", "")
	if not KEY.fullmatch(key or ""):
		raise ValueError("Paste the API key from Simply.com (Account, API keys).")
	return {"key": key}


def save(settings, path=SETTINGS):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(settings, stream)
	os.replace(temporary, path)


def remove(path=SETTINGS):
	Path(path).unlink(missing_ok=True)


def call(settings, method, endpoint, body=None, opener=None):
	"""One call to Simply.com's API: what it answered ({} for none), or a SimplyError with what it said"""
	if not settings:
		raise SimplyError("No Simply.com account is set up (Settings, DNS).")
	headers = {"Authorization": f"Bearer {settings['key']}", "Accept": "application/json", "User-Agent": "Harbor"}
	if body is not None:
		headers["Content-Type"] = "application/json"
	request = urllib.request.Request(API + endpoint, method=method, headers=headers, data=json.dumps(body).encode() if body is not None else None)
	try:
		with (opener or urllib.request.urlopen)(request, timeout=30) as response:
			text = response.read().decode()
	except urllib.error.HTTPError as error:
		try:
			said = json.loads(error.read().decode() or "{}").get("error") or ""
		except (ValueError, AttributeError):
			said = ""
		if error.code == 401:
			said = said or "the API key was not taken"
		elif error.code == 409:
			said = said or "the domain is locked for changes at its registry"
		elif error.code == 429:
			said = said or "too many calls: try again in a minute"
		raise SimplyError(f"Simply.com answered {error.code}" + (f": {said}" if said else ".")) from None
	except (OSError, ValueError) as error:
		raise SimplyError(f"Simply.com was not reached: {error}") from None
	try:
		return json.loads(text) if text.strip() else {}
	except ValueError:
		raise SimplyError("Simply.com answered something that is not JSON.") from None


def products(settings, opener=None):
	"""The account's domains: [{object, name, name_idn, managed, name_servers}], the object being what the other calls
	take; the name servers as Simply.com has them (its registry is asked by name_servers)"""
	found = []
	for item in call(settings, "GET", "/my/products/", opener=opener).get("products") or []:
		domain = item.get("domain") or {}
		name = str(domain.get("name") or item.get("name") or "").lower().rstrip(".")
		if item.get("object") and name and not item.get("cancelled"):
			servers = [str(server).lower().rstrip(".") for server in (item.get("servers") or {}).get("nameservers") or []]
			found.append({"object": str(item["object"]), "name": name, "name_idn": str(domain.get("name_idn") or "").lower(), "managed": bool(domain.get("managed", True)),
				"name_servers": servers})
	return found


def verify(settings, opener=None):
	"""Whether the key works, before it is kept: the domains it reaches, counted"""
	return len(products(settings, opener=opener))


def product_of(settings, name, opener=None):
	"""The account's product for a domain (Cloudflare names it in punycode or as it reads), or None"""
	name = name.lower().rstrip(".")
	try:
		ascii_name = name.encode("idna").decode("ascii")
	except UnicodeError:
		ascii_name = name
	return next((item for item in products(settings, opener=opener) if ascii_name in (item["name"], item["name_idn"]) or name in (item["name"], item["name_idn"])), None)


def _path(product):
	return "/my/products/" + urllib.parse.quote(product, safe="") + "/"


def records(settings, product, opener=None):
	"""The domain's records at Simply.com: [{record_id, type, name, data, ttl, priority}]"""
	return call(settings, "GET", _path(product) + "dns/records/", opener=opener).get("records") or []


def name_servers(settings, product, opener=None):
	"""The name servers its registry has for it now (not only Simply.com's own idea of them)"""
	return [str(item).lower().rstrip(".") for item in call(settings, "GET", _path(product) + "registry/nameservers/", opener=opener).get("nameservers") or []]


def set_name_servers(settings, product, servers, opener=None):
	servers = [str(item).lower().rstrip(".") for item in servers or []]
	if not 2 <= len(servers) <= 13:
		raise ValueError("A domain needs 2 to 13 name servers.")
	call(settings, "PUT", _path(product) + "registry/nameservers/", {"nameservers": servers}, opener=opener)


def dnssec_keys(settings, product, opener=None):
	"""The DS or DNSKEY records its registry has for it: [{type, data}]"""
	return call(settings, "GET", _path(product) + "registry/dnssec/", opener=opener).get("dnssec_keys") or []


def add_ds(settings, product, ds, opener=None):
	"""A DS record (key_tag algorithm digest_type digest) put at the registry: DNSSEC on with the key of whoever signs its
	zone (Cloudflare)"""
	if not re.fullmatch(r"\d+ \d+ \d+ [0-9A-Fa-f]+", str(ds or "").strip()):
		raise ValueError("That is not a DS record.")
	call(settings, "POST", _path(product) + "registry/dnssec/", {"type": "ds", "data": ds.strip()}, opener=opener)


def remove_dnssec(settings, product, opener=None):
	"""DNSSEC off at its registry: every DS and DNSKEY record of the domain taken away"""
	call(settings, "DELETE", _path(product) + "registry/dnssec/", opener=opener)


def keeps_dns(servers):
	"""Whether name servers are Simply.com's: then its DNS is kept there, and moving it is offered"""
	return bool(servers) and all(NAME_SERVERS.search(str(item).rstrip(".")) for item in servers)


def _full_name(name, zone):
	name = str(name or "").strip().rstrip(".").lower()
	if name in ("", "@") or name == zone:
		return zone
	return name if name.endswith("." + zone) else f"{name}.{zone}"


def _ttl(value):
	try:
		seconds = int(value)
	except (TypeError, ValueError):
		return 1
	return next((ttl for ttl in TTLS if ttl >= seconds), TTLS[-1])


def cloudflare_body(record, zone):
	"""A Simply.com record as Cloudflare takes it (DNS only, never proxied), or None when it is not copied: a type
	Cloudflare keeps itself (SOA, the zone's own NS, DNSSEC's) or one it has no place for"""
	kind = str(record.get("type") or "").upper()
	name = _full_name(record.get("name"), zone)
	data = str(record.get("data") or "").strip()
	if kind not in COPIED or not data or (kind == "NS" and name == zone):
		return None
	ttl = _ttl(record.get("ttl"))
	priority = record.get("priority")
	if kind == "ALIAS":
		# Cloudflare flattens a CNAME at the zone itself: the same as Simply.com's ALIAS
		kind = "CNAME"
	if kind == "SPF":
		kind = "TXT"
	if kind == "MX" and re.fullmatch(r"\d+\s+\S+", data):
		# The priority written in front of the host, should it be
		priority, data = data.split()
	if kind in ("CNAME", "MX", "NS"):
		data = data.rstrip(".")
	if kind == "TXT":
		# Kept in quotes, as Cloudflare and Harbor's own records keep it; a long one Simply.com split stays as its parts
		data = data if data.startswith('"') and data.endswith('"') else f'"{data}"'
	if kind == "SRV":
		parts = data.split()
		# Simply.com keeps the priority apart: weight port target (or all four with the priority first)
		if len(parts) == 4:
			priority, parts = parts[0], parts[1:]
		if len(parts) != 3:
			return None
		try:
			return {"type": "SRV", "name": name, "ttl": ttl, "data": {"priority": int(priority or 0), "weight": int(parts[0]), "port": int(parts[1]),
				"target": parts[2].rstrip(".")}}
		except ValueError:
			return None
	if kind == "CAA":
		match = re.fullmatch(r'(\d+)\s+(issue|issuewild|iodef)\s+"?(.*?)"?', data)
		if not match:
			return None
		return {"type": "CAA", "name": name, "ttl": ttl, "data": {"flags": int(match[1]), "tag": match[2], "value": match[3]}}
	body = {"type": kind, "name": name, "content": data, "ttl": ttl}
	if kind == "MX":
		try:
			body["priority"] = int(priority or 0)
		except (TypeError, ValueError):
			body["priority"] = 0
	if kind in ("A", "AAAA", "CNAME"):
		body["proxied"] = False
	return body


def _same(body, record):
	"""Whether Cloudflare has the record already (its own scan may have found it), compared as DNS answers it"""
	if body["type"] != record["type"] or body["name"].lower() != str(record["name"]).lower():
		return False
	if "data" in body:
		have = record.get("data") or {}
		return all(str(have.get(key, "")).rstrip(".").lower() == str(value).rstrip(".").lower() for key, value in body["data"].items())
	norm = lambda value: re.sub(r'"\s*"', "", str(value or "")).strip('"').rstrip(".").lower()
	return norm(body["content"]) == norm(record.get("content"))


def plan(simply_records, cloudflare_records, zone):
	"""What a move makes in Cloudflare: (to make [body], already there [body], left out [record])"""
	make, there, left = [], [], []
	for record in simply_records:
		body = cloudflare_body(record, zone)
		kind = str(record.get("type") or "").upper()
		if body is None:
			# The zone's own NS and SOA Cloudflare keeps itself: not said to be left out
			if kind not in ("SOA", "DS", "DNSKEY") and not (kind == "NS" and _full_name(record.get("name"), zone) == zone):
				left.append(record)
			continue
		(there if any(_same(body, item) for item in cloudflare_records) else make).append(body)
	return make, there, left


def move_to_cloudflare(settings, cloudflare, cloudflare_settings, zone, step=None, opener=None, cf_opener=None):
	"""A domain at Simply.com moved to Cloudflare: its records made there, DNSSEC off, its name servers Cloudflare's.
	zone is Cloudflare's {id, name, name_servers}; cloudflare the lib/cloudflare module. step(text) is told each one
	done. What was done: {made, there, left, dnssec, servers}"""
	step = step or (lambda text: None)
	servers = zone.get("name_servers") or []
	if len(servers) < 2:
		raise ValueError("Cloudflare has not given the domain its name servers yet.")
	product = product_of(settings, zone["name"], opener=opener)
	if not product:
		raise ValueError(f"{zone['name']} is not in the Simply.com account.")
	make, there, left = plan(records(settings, product["object"], opener=opener), cloudflare.records(cloudflare_settings, zone["id"], opener=cf_opener), zone["name"])
	failed = []
	for body in make:
		try:
			cloudflare.create(cloudflare_settings, zone["id"], body, opener=cf_opener)
		except cloudflare.CloudflareError as exc:
			failed.append(f"{body['type']} {body['name']}: {exc}")
	if failed:
		# Its name servers are not moved while a record is missing in Cloudflare: the domain would lose it
		raise SimplyError("Cloudflare did not take every record, so the name servers are not moved: " + "; ".join(failed))
	step(f"{len(make)} record{'' if len(make) == 1 else 's'} made in Cloudflare" + (f" ({len(there)} there already)" if there else ""))
	keys = dnssec_keys(settings, product["object"], opener=opener)
	if keys:
		remove_dnssec(settings, product["object"], opener=opener)
		step("DNSSEC taken off at the registry")
	set_name_servers(settings, product["object"], servers, opener=opener)
	step("Name servers set to " + ", ".join(servers))
	return {"made": len(make), "there": len(there), "left": [f"{item.get('type')} {item.get('name') or '@'}" for item in left], "dnssec": bool(keys), "servers": servers}


# ---- The other way: a domain in Cloudflare moved back to Simply.com's DNS
# Simply.com's own name servers, set at the registry when its DNS is kept there again
SIMPLY_NAME_SERVERS = ("ns1.simply.com", "ns2.simply.com", "ns3.simply.com")


def create_record(settings, product, body, opener=None):
	return call(settings, "POST", _path(product) + "dns/records/", body, opener=opener)


def _relative(name, zone):
	"""A full name as Simply.com writes it: @ for the zone itself, else the part before it"""
	name = str(name or "").rstrip(".").lower()
	return "@" if name == zone else name[:-len(zone) - 1] if name.endswith("." + zone) else name


def simply_body(record, zone, full_names=False):
	"""A Cloudflare record as Simply.com takes it, or None: Cloudflare's own NS of the zone, and types Simply.com has no
	place for. full_names: the names written whole, as the records Simply.com has already are"""
	kind = str(record.get("type") or "").upper()
	name = str(record.get("name") or "").rstrip(".").lower()
	if kind not in ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA") or (kind == "NS" and name == zone):
		return None
	ttl = int(record.get("ttl") or 1)
	body = {"type": kind, "name": name if full_names else _relative(name, zone), "ttl": 3600 if ttl == 1 else ttl}
	data = record.get("data") if isinstance(record.get("data"), dict) else {}
	if kind == "SRV":
		body.update(data=f"{data.get('weight', 0)} {data.get('port', 0)} {str(data.get('target') or '').rstrip('.')}", priority=int(data.get("priority") or 0))
	elif kind == "CAA":
		body["data"] = f"{int(data.get('flags') or 0)} {data.get('tag', 'issue')} \"{data.get('value', '')}\""
	else:
		content = str(record.get("content") or "")
		if kind == "TXT":
			# Cloudflare keeps it in quotes, a long one as parts: Simply.com is given the text itself
			content = re.sub(r'"\s*"', "", content.strip()).strip('"') if content.strip().startswith('"') else content
		body["data"] = content.rstrip(".") if kind in ("CNAME", "MX", "NS") else content
		if kind == "MX":
			body["priority"] = int(record.get("priority") or 0)
	return body


def _same_at_simply(body, record, zone):
	if body["type"] != str(record.get("type") or "").upper() or _full_name(body["name"], zone) != _full_name(record.get("name"), zone):
		return False
	norm = lambda value: re.sub(r'"\s*"', "", str(value or "")).strip().strip('"').rstrip(".").lower()
	if norm(body["data"]) != norm(record.get("data")):
		return False
	return "priority" not in body or int(record.get("priority") or 0) == body["priority"]


def plan_back(cloudflare_records, simply_records, zone):
	"""What a move back makes at Simply.com: (to make [body], already there [body], left out [record])"""
	full_names = any(str(item.get("name") or "").rstrip(".").lower().endswith("." + zone) or str(item.get("name") or "").rstrip(".").lower() == zone
		for item in simply_records)
	make, there, left = [], [], []
	for record in cloudflare_records:
		body = simply_body(record, zone, full_names)
		if body is None:
			if not (record.get("type") == "NS" and str(record.get("name") or "").rstrip(".").lower() == zone):
				left.append(record)
			continue
		(there if any(_same_at_simply(body, item, zone) for item in simply_records) else make).append(body)
	return make, there, left


def move_to_simply(settings, cloudflare, cloudflare_settings, zone, step=None, opener=None, cf_opener=None):
	"""A domain in Cloudflare moved back to Simply.com's DNS: the records Cloudflare has made at Simply.com (one that
	went through Cloudflare's proxy points at the server itself again), Cloudflare's DNSSEC taken off at the registry,
	then Simply.com's name servers set. Cloudflare's zone is left: it can be removed once the move is seen to work"""
	step = step or (lambda text: None)
	product = product_of(settings, zone["name"], opener=opener)
	if not product:
		raise ValueError(f"{zone['name']} is not in the Simply.com account.")
	make, there, left = plan_back(cloudflare.records(cloudflare_settings, zone["id"], opener=cf_opener), records(settings, product["object"], opener=opener), zone["name"])
	failed = []
	for body in make:
		try:
			create_record(settings, product["object"], body, opener=opener)
		except SimplyError as exc:
			failed.append(f"{body['type']} {body['name']}: {exc}")
	if failed:
		raise SimplyError("Simply.com did not take every record, so the name servers are not moved: " + "; ".join(failed))
	step(f"{len(make)} record{'' if len(make) == 1 else 's'} made at Simply.com" + (f" ({len(there)} there already)" if there else ""))
	keys = dnssec_keys(settings, product["object"], opener=opener)
	if keys:
		remove_dnssec(settings, product["object"], opener=opener)
		step("Cloudflare's DNSSEC taken off at the registry")
	set_name_servers(settings, product["object"], SIMPLY_NAME_SERVERS, opener=opener)
	step("Name servers set to " + ", ".join(SIMPLY_NAME_SERVERS))
	return {"made": len(make), "there": len(there), "left": [f"{item.get('type')} {item.get('name')}" for item in left], "dnssec": bool(keys),
		"servers": list(SIMPLY_NAME_SERVERS)}


# ---- A domain's records kept at Simply.com, changed from Harbor as Cloudflare's are
# The types Harbor's record dialog has (app.js DNS_TYPES, but PTR): others are shown, not changed
EDITABLE = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA")


def update_record(settings, product, record_id, body, opener=None):
	call(settings, "PUT", _path(product) + f"dns/records/{int(record_id)}/", body, opener=opener)


def delete_record(settings, product, record_id, opener=None):
	call(settings, "DELETE", _path(product) + f"dns/records/{int(record_id)}/", opener=opener)


def writes_full_names(simply_records, zone):
	"""Whether Simply.com writes this domain's names whole (www.example.dk) rather than as the part before it (www)"""
	return any(str(item.get("name") or "").rstrip(".").lower() == zone or str(item.get("name") or "").rstrip(".").lower().endswith("." + zone)
		for item in simply_records)


def shown_record(record, zone):
	"""A record at Simply.com as Harbor shows Cloudflare's: {id, type, name (whole), content, priority, ttl, data (SRV, CAA),
	proxied, proxiable, readonly}. One of a type Harbor's dialog has not is shown only"""
	kind = str(record.get("type") or "").upper()
	data = str(record.get("data") or "")
	shown = {"id": str(record.get("record_id", "")), "type": kind, "name": _full_name(record.get("name"), zone), "content": data,
		"priority": record.get("priority"), "ttl": int(record.get("ttl") or 3600), "proxied": False, "proxiable": False, "data": None,
		# The domain's own name servers Simply.com keeps itself: shown, not changed
		"readonly": kind not in EDITABLE or kind == "NS" and _full_name(record.get("name"), zone) == zone}
	if kind == "SRV":
		parts = data.split()
		if len(parts) == 4:
			shown["priority"], parts = int(parts[0]), parts[1:]
		if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
			shown["data"] = {"priority": int(shown["priority"] or 0), "weight": int(parts[0]), "port": int(parts[1]), "target": parts[2].rstrip(".")}
			shown["content"] = f"{shown['data']['priority']} {data}" if len(data.split()) == 3 else data
		else:
			shown["readonly"] = True
	elif kind == "CAA":
		match = re.fullmatch(r'(\d+)\s+(issue|issuewild|iodef)\s+"?(.*?)"?', data)
		if match:
			shown["data"] = {"flags": int(match[1]), "tag": match[2], "value": match[3]}
		else:
			shown["readonly"] = True
	elif kind == "TXT" and not data.startswith('"'):
		# Shown in quotes, as Cloudflare's are (the dialog takes them off)
		shown["content"] = f'"{data}"'
	return shown


# ---- Records locked for users by an administrator, as Cloudflare's are (kept by Harbor: Simply.com has no such thing).
# Open unless locked: Simply.com has no proxy, which locks Cloudflare's until opened
def load_locks(path):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) else {}


def is_locked(locks, domain, record_id):
	return bool((locks.get(str(domain).lower()) or {}).get(str(record_id)))


def set_lock(path, domain, record_id, locked):
	"""A record locked (True) or opened (False) for users; None forgets it (a deleted record)"""
	if not str(record_id).isdigit():
		raise ValueError("Unknown record")
	locks = load_locks(path)
	domain = str(domain).lower()
	kept = locks.setdefault(domain, {})
	if locked:
		kept[str(record_id)] = True
	else:
		kept.pop(str(record_id), None)
	if not kept:
		locks.pop(domain, None)
	path = Path(path)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	temporary.write_text(json.dumps(locks), encoding="utf-8")
	os.replace(temporary, path)
