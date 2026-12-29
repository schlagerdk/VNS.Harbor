"""Mail in Harbor, from mailcow (phase 15 of dev/HARBOR.md): the mailcow server Harbor uses, its state, domains,
mailboxes and aliases, and the DNS records a domain needs.

The server is kept as Harbor's other secrets (/etc/harbor/secrets/mailcow.json, root only): its host and an API key
with read and write access (mailcow, Configuration, Access, API). Never sent to a page: the admin shows only the host.
mailcow answers 200 to a write that failed too: its messages say which (type success, or danger with the reason).
"""
from concurrent.futures import ThreadPoolExecutor
from email.header import decode_header, make_header
from email.parser import HeaderParser
import ipaddress
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

SETTINGS = Path("/etc/harbor/secrets/mailcow.json")
HOST = re.compile(r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
# A DNS name that may have labels such as _spf
SPF_NAME = re.compile(r"(?:[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
KEY = re.compile(r"[A-Za-z0-9-]{16,128}")
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
LOCAL_PART = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
# The DKIM key mailcow makes for a new domain, and its selector: Harbor's own (vns._domainkey), not mailcow's dkim,
# which a relay domain's own mail server (often a mailcow too) may sign with in the same DNS
DKIM_SELECTOR = "vns"
DKIM_BITS = 2048
# What a domain's mail policy says when Harbor makes it: mail from elsewhere quarantined, as a start
SPF = "v=spf1 mx ~all"
DMARC = "v=DMARC1; p=quarantine"
# mailcow's messages, in words; the rest as mailcow says them (domain_exists → domain exists)
MESSAGES = {
	"domain_exists": "The domain is in mailcow already.", "domain_not_empty": "The domain still has mailboxes: delete them first.",
	"domain_not_found": "mailcow has no such domain.", "object_exists": "That address is taken.",
	"targetd_relay_domain": "mailcow takes no alias domain for a relay domain: make it a domain of its own.",
	"alias_domain_invalid": "That name is a domain or alias domain in mailcow already, or not a domain name.",
	"aliasd_targetd_identical": "An alias domain is another name than the domain itself.",
	"max_mailbox_exceeded": "The domain has as many mailboxes as it may.", "max_alias_exceeded": "The domain has as many aliases as it may.",
	"mailbox_quota_exceeded": "That is more than the domain's quota leaves.", "password_complexity": "The password is too weak for mailcow's password policy.",
	"password_mismatch": "The passwords do not match.", "is_alias_or_mailbox": "That address is a mailbox or an alias already.",
	"goto_invalid": "A destination is not a valid address.", "access_denied": "mailcow refused it: the API key may not do that.",
	"domain_invalid": "That is not a domain mailcow takes.", "mailbox_invalid": "That is not a valid address.",
	"alias_invalid": "That is not a valid alias.", "quota_not_0_not_numeric": "Give the quota in MB.",
}


class MailcowError(Exception):
	"""mailcow said no, or was not reached: its message, for the admin to show"""


class RspamdPasswordError(MailcowError):
	"""Rspamd did not take the password of its own UI"""


# mailcow's own releases on GitHub (2026-12, 2026-12a, 2026-12b, which sort as they are written), kept ten minutes
VERSION = re.compile(r"\d{4}-\d{2}[a-z]?")
RELEASES = {"checked": 0.0, "found": []}


def releases(installed, opener=urllib.request.urlopen):
	"""What the releases after the one installed bring, newest first; that one's own when none is newer"""
	if not RELEASES["found"] or time.monotonic() - RELEASES["checked"] > 600:
		request = urllib.request.Request("https://api.github.com/repos/mailcow/mailcow-dockerized/releases?per_page=30",
			headers={"User-Agent": "VNS-Admin", "Accept": "application/vnd.github+json"})
		try:
			with opener(request, timeout=10) as response:
				data = json.loads(response.read(4 * 1024 * 1024).decode("utf-8", "replace"))
		except (OSError, ValueError):
			raise MailcowError("mailcow's releases could not be read from GitHub right now. Try again in a minute.") from None
		found = [{"version": item["tag_name"], "name": str(item.get("name") or item["tag_name"])[:200], "notes": str(item.get("body") or "")[:20000],
			"url": str(item.get("html_url") or ""), "date": str(item.get("published_at") or "")} for item in data if isinstance(item, dict)
			and not item.get("draft") and not item.get("prerelease") and VERSION.fullmatch(str(item.get("tag_name") or ""))]
		RELEASES.update(checked=time.monotonic(), found=sorted(found, key=lambda item: item["version"], reverse=True))
	newer = [item for item in RELEASES["found"] if item["version"] > installed]
	return newer or [item for item in RELEASES["found"] if item["version"] == installed]


def load(path=SETTINGS):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) and found.get("host") and found.get("key") else {}


def shown(settings):
	"""What a page may know of the server: whether there is one, its host, and the server in Servers it runs on; never
	the key"""
	return {"configured": True, "host": settings["host"], "server": settings.get("server", ""), "spf": settings.get("spf", "")} if settings else {"configured": False}


def validate(data, current=None):
	"""{host, key}; an empty key keeps the one saved for the same host"""
	current = current or {}
	if not isinstance(data, dict):
		raise ValueError("Enter the mailcow server and its API key.")
	host = str(data.get("host") or "").strip().lower().removeprefix("https://").rstrip("/")
	if not HOST.fullmatch(host):
		raise ValueError("Enter the mailcow server's name, such as mail.example.com.")
	key = str(data.get("key") or "").strip() or (current.get("key", "") if current.get("host") == host else "")
	if not KEY.fullmatch(key or ""):
		raise ValueError("Paste the API key from mailcow (Configuration, Access, API: read and write).")
	settings = {"host": host, "key": key}
	# The shared SPF record each domain's SPF includes, chosen: else found by itself beside the server (spf_include)
	spf = str(data.get("spf") or "").strip().lower().removeprefix("include:").rstrip(".")
	if spf:
		if not SPF_NAME.fullmatch(spf):
			raise ValueError("Enter the shared SPF record's name, such as _spf.example.com, or leave it empty.")
		settings["spf"] = spf
	# Rspamd's own password (for Clear), the server in Servers it runs on with the names of its relay networks, and
	# whether it shares domains with Google (split delivery, its loop protection): they stay with the same server
	if current.get("host") == host:
		settings.update({name: current[name] for name in ("rspamd_password", "server", "labels", "address", "pins", "split_delivery") if current.get(name)})
	return settings


def save(settings, path=SETTINGS):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(settings, stream)
	os.replace(temporary, path)


def remove(path=SETTINGS):
	Path(path).unlink(missing_ok=True)


def said(message):
	"""One of mailcow's messages in words: a key alone, or a key with its values"""
	parts = message if isinstance(message, list) else [message]
	key = str(parts[0]) if parts else ""
	words = MESSAGES.get(key) or key.replace("_", " ").capitalize()
	values = [str(value) for value in parts[1:] if isinstance(value, (str, int)) and str(value)]
	return f"{words} ({', '.join(values)})" if values and key not in MESSAGES else words


def pinned_answer(settings, request):
	"""The request sent to the server's own address (settings' address), over TLS to the certificate Harbor read on it
	over SSH (its pins), before DNS points the name there or a real certificate is issued: its answer as urlopen gives
	one, or None when the address gives another certificate (then the name is asked, as always). Nothing of the
	request, its API key above all, is sent before the certificate is seen to be that one"""
	import hashlib
	import http.client
	import io
	import socket
	import ssl
	address, pins = settings.get("address"), settings.get("pins") or []
	if not address or not pins:
		return None
	context = ssl.create_default_context()
	context.check_hostname = False
	context.verify_mode = ssl.CERT_NONE
	try:
		raw = socket.create_connection((address, 443), timeout=30)
	except OSError:
		return None
	tls = context.wrap_socket(raw, server_hostname=settings["host"])
	if hashlib.sha256(tls.getpeercert(binary_form=True) or b"").hexdigest() not in pins:
		tls.close()
		return None
	connection = http.client.HTTPConnection(address, 443, timeout=30)
	connection.sock = tls
	url = urllib.parse.urlsplit(request.full_url)
	headers = {**dict(request.header_items()), "Host": settings["host"]}
	connection.request(request.get_method(), url.path + (f"?{url.query}" if url.query else ""), body=request.data, headers=headers)
	response = connection.getresponse()
	data = response.read()
	connection.close()
	if response.status >= 400:
		raise urllib.error.HTTPError(request.full_url, response.status, response.reason, response.headers, io.BytesIO(data))
	return io.BytesIO(data)


def _open(settings, request, opener=None):
	"""A request to mailcow: by its pinned certificate at its own address while that is the one it has, else by its name"""
	if opener:
		return opener(request, timeout=30)
	return pinned_answer(settings, request) or urllib.request.urlopen(request, timeout=30)


def call(settings, method, endpoint, body=None, opener=None, text=False):
	"""One call to mailcow's API: its answer (text: as it came, for the few that answer plain text though they say
	JSON), or a MailcowError with what it said (a write's messages are read: mailcow answers 200 to one that failed)"""
	if not settings:
		raise MailcowError("No mailcow server is set up (Settings, Mail).")
	request = urllib.request.Request(f"https://{settings['host']}/api/v1/{endpoint}", method=method,
	                                 headers={"X-API-Key": settings["key"], "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Harbor"},
	                                 data=json.dumps(body).encode() if body is not None else None)
	try:
		with _open(settings, request, opener) as response:
			if text:
				return response.read().decode(errors="replace")
			answer = json.loads(response.read().decode() or "{}")
	except urllib.error.HTTPError as error:
		try:
			answer = json.loads(error.read().decode() or "{}")
		except ValueError:
			answer = {}
		if error.code in (401, 403):
			raise MailcowError("mailcow did not take the API key, or not from this server's address (mailcow, Configuration, Access, API: Allow API access from).") from None
		raise MailcowError(answer.get("msg") if isinstance(answer, dict) and isinstance(answer.get("msg"), str) else f"mailcow answered {error.code}.") from None
	except (OSError, ValueError) as error:
		raise MailcowError(f"mailcow was not reached: {error}") from None
	# A refusal of the key itself comes as {"type": "error", "msg": "authentication failed"}
	if isinstance(answer, dict) and answer.get("type") == "error":
		message = str(answer.get("msg") or "")
		if "authentication" in message.lower() or "api" in message.lower():
			raise MailcowError("mailcow did not take the API key, or not from this server's address (mailcow, Configuration, Access, API: Allow API access from).")
		raise MailcowError(said(message) if message else "mailcow refused it.")
	if method == "POST" and isinstance(answer, list):
		failed = [said(item.get("msg")) for item in answer if isinstance(item, dict) and item.get("type") in ("danger", "error")]
		if failed:
			raise MailcowError(" ".join(dict.fromkeys(failed)))
	return answer


def listed(answer):
	"""A listing: mailcow answers {} where there is none"""
	return answer if isinstance(answer, list) else []


# ---- the server
def verify(settings, opener=None):
	"""Whether the server and key work, before they are kept: its version"""
	answer = call(settings, "GET", "get/status/version", opener=opener)
	if not isinstance(answer, dict) or "version" not in answer:
		raise MailcowError("That does not answer as mailcow does.")
	# A read-only key reads too: a write it may not do is told by a domain's own edit, so the key's access is asked
	return answer.get("version") or "unknown"


def status(settings, opener=None):
	"""Its state: {version, containers: [{name, state}], running, total, disk: {used, total, percent}}"""
	version = call(settings, "GET", "get/status/version", opener=opener).get("version") or ""
	containers = call(settings, "GET", "get/status/containers", opener=opener)
	found = []
	for item in (containers.values() if isinstance(containers, dict) else containers if isinstance(containers, list) else []):
		if isinstance(item, dict) and item.get("container"):
			found.append({"name": item["container"].removesuffix("-mailcow"), "state": item.get("state", ""), "image": item.get("image", "")})
	found.sort(key=lambda item: item["name"])
	disk = call(settings, "GET", "get/status/vmail", opener=opener)
	disk = disk if isinstance(disk, dict) else {}
	return {"version": version, "containers": found, "running": sum(item["state"] == "running" for item in found), "total": len(found),
	        "disk": {"used": disk.get("used", ""), "total": disk.get("total", ""), "percent": str(disk.get("used_percent", "")).rstrip("%")}}


# ---- domains
def domain_name(value):
	name = str(value or "").strip().lower().rstrip(".")
	try:
		name = name.encode("idna").decode("ascii")
	except (UnicodeError, ValueError):
		raise ValueError("That is not a domain.") from None
	if not DOMAIN.fullmatch(name):
		raise ValueError("That is not a domain.")
	return name


def ascii_host(value):
	"""A name as DNS compares it: lower case, no end dot, æ, ø and å as punycode. Cloudflare gives a zone's and its
	records' names with æ, ø and å as they read (tømrerentreprisen.dk), mailcow in punycode (xn--tmrerentreprisen-lxb.dk):
	each compared so, they are the same name"""
	name = str(value or "").strip().lower().rstrip(".")
	try:
		return name.encode("idna").decode("ascii")
	except (UnicodeError, ValueError):
		return name


def mib(value):
	"""A size mailcow gives in bytes, in MB"""
	try:
		return int(int(value) / 1048576)
	except (TypeError, ValueError):
		return 0


# How a domain takes mail: its mailboxes here (""), or relayed to its own mail server (backup MX) for its known
# recipients, all of them, or those without a mailbox here, as mailcow's own badges say it
RELAYS = {"": "Mailboxes here", "relay": "Relay", "all": "Relay All", "nonlocal": "Relay Non-Local"}


def relay_of(item):
	flag = lambda key: str(item.get(key + "_int", item.get(key, 0)) or 0) == "1"
	if not flag("backupmx"):
		return ""
	return "nonlocal" if flag("relay_unknown_only") else "all" if flag("relay_all_recipients") else "relay"


def relay_fields(value):
	"""What mailcow is sent for a domain's relay: backupmx, relay_all_recipients and relay_unknown_only"""
	if value not in RELAYS:
		raise ValueError("Choose how the domain takes mail.")
	return {"backupmx": int(bool(value)), "relay_all_recipients": int(value in ("all", "nonlocal")), "relay_unknown_only": int(value == "nonlocal")}


def domain_item(item):
	return {"domain": item.get("domain_name", ""), "relay": relay_of(item), "name": item.get("domain_h_name") or item.get("domain_name", ""),
	        "description": item.get("description", ""), "active": bool(int(item.get("active_int", item.get("active", 1)) or 0)),
	        "mailboxes": int(item.get("mboxes_in_domain") or 0), "max_mailboxes": int(item.get("max_num_mboxes_for_domain") or 0),
	        "aliases": int(item.get("aliases_in_domain") or 0), "max_aliases": int(item.get("max_num_aliases_for_domain") or 0),
	        "quota_mb": mib(item.get("max_quota_for_domain")), "mailbox_quota_mb": mib(item.get("max_quota_for_mbox")),
	        "default_quota_mb": mib(item.get("def_quota_for_mbox")), "used_mb": mib(item.get("bytes_total")),
	        "assigned_mb": mib(item.get("quota_used_in_domain")), "messages": int(item.get("msgs_total") or 0)}


def domains(settings, opener=None):
	return sorted((domain_item(item) for item in listed(call(settings, "GET", "get/domain/all", opener=opener)) if isinstance(item, dict)),
	              key=lambda item: item["domain"])


def domain(settings, name, opener=None):
	answer = call(settings, "GET", f"get/domain/{urllib.parse.quote(domain_name(name))}", opener=opener)
	if not isinstance(answer, dict) or not answer.get("domain_name"):
		raise MailcowError("mailcow has no such domain.")
	return domain_item(answer)


def whole(value, low, high, what):
	try:
		number = int(value)
	except (TypeError, ValueError):
		raise ValueError(f"Give the {what} as a number.") from None
	if not low <= number <= high:
		raise ValueError(f"The {what} is {low} to {high}.")
	return number


def domain_limits(data):
	"""A domain's limits, checked: mailboxes, aliases, its total quota and each mailbox's (MB)"""
	limits = {"mailboxes": whole(data.get("mailboxes"), 1, 10000, "number of mailboxes"),
	          "aliases": whole(data.get("aliases"), 0, 100000, "number of aliases"),
	          "quota": whole(data.get("quota_mb"), 1, 100 * 1024 * 1024, "domain's quota"),
	          "maxquota": whole(data.get("mailbox_quota_mb"), 1, 100 * 1024 * 1024, "quota of a mailbox")}
	if limits["maxquota"] > limits["quota"]:
		raise ValueError("A mailbox's quota cannot be more than the domain's.")
	limits["defquota"] = min(whole(data.get("default_quota_mb") or limits["maxquota"], 1, 100 * 1024 * 1024, "default quota"), limits["maxquota"])
	return limits


# A Relay All domain has no mailboxes or aliases here: its limits are the least mailcow takes (a quota is at least 1 MB)
RELAY_ALL_LIMITS = {"mailboxes": 0, "aliases": 0, "quota": 1, "maxquota": 1, "defquota": 1}


def limits_for(data):
	"""A domain's limits as sent, or the least for one that relays all its mail"""
	return dict(RELAY_ALL_LIMITS) if (data.get("relay") or "") == "all" else domain_limits(data)


def add_domain(settings, data, opener=None):
	"""A new domain with its limits and its DKIM key, made in one call"""
	name = domain_name(data.get("domain"))
	body = {"domain": name, "description": str(data.get("description") or name)[:255], **limits_for(data), **relay_fields(data.get("relay") or ""), "active": 1,
	        "dkim_selector": DKIM_SELECTOR, "key_size": DKIM_BITS, "restart_sogo": 1}
	call(settings, "POST", "add/domain", body, opener=opener)
	return name


def edit_domain(settings, name, data, opener=None):
	attr = {**limits_for(data), "active": 1 if data.get("active", True) else 0}
	if "relay" in data:
		attr.update(relay_fields(data.get("relay") or ""))
	call(settings, "POST", "edit/domain", {"items": [domain_name(name)], "attr": attr}, opener=opener)


def delete_domain(settings, name, opener=None):
	"""A domain with its mailboxes (and their mail) and DKIM key: mailcow deletes a domain only once it is empty"""
	name = domain_name(name)
	boxes = [item["address"] for item in mailboxes(settings, name, opener=opener)]
	if boxes:
		call(settings, "POST", "delete/mailbox", boxes, opener=opener)
	call(settings, "POST", "delete/domain", [name], opener=opener)
	try:
		call(settings, "POST", "delete/dkim", [name], opener=opener)
	except MailcowError:
		pass
	return len(boxes)


def dkim(settings, name, opener=None):
	"""{selector, txt}, or None without a key"""
	answer = call(settings, "GET", f"get/dkim/{urllib.parse.quote(domain_name(name))}", opener=opener)
	if not isinstance(answer, dict) or not answer.get("dkim_txt"):
		return None
	return {"selector": answer.get("dkim_selector") or "dkim", "txt": answer["dkim_txt"]}


def add_dkim(settings, name, opener=None):
	call(settings, "POST", "add/dkim", {"domains": domain_name(name), "dkim_selector": DKIM_SELECTOR, "key_size": DKIM_BITS}, opener=opener)


def new_dkim_key(bits=DKIM_BITS, run=None):
	"""A new DKIM key made here (openssl): (its private key as PEM, its public key as a DKIM record's p= has it)"""
	import subprocess
	run = run or subprocess.run
	try:
		made = run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{int(bits)}"], capture_output=True, text=True, timeout=60)
		public = run(["openssl", "pkey", "-pubout"], input=made.stdout, capture_output=True, text=True, timeout=30) if made.returncode == 0 else None
	except (OSError, subprocess.SubprocessError):
		made = public = None
	if not made or made.returncode or "PRIVATE KEY" not in made.stdout or not public or public.returncode:
		raise MailcowError("A new DKIM key could not be made here (openssl).")
	key = "".join(line.strip() for line in public.stdout.splitlines() if line.strip() and not line.startswith("-----"))
	if not key:
		raise MailcowError("A new DKIM key could not be made here (openssl).")
	return made.stdout.strip() + "\n", key


def dkim_txt(public):
	"""A DKIM record's text for a public key, as mailcow writes its own"""
	return f"v=DKIM1;k=rsa;t=s;s=email;p={public}"


# A new key made ready for a domain whose DNS is kept elsewhere: its record sent to whoever keeps it, while mailcow goes
# on signing with the old key; put in mailcow once the record is seen in public DNS. Kept as the other secrets
PENDING_DKIM = Path("/etc/harbor/secrets/dkim-pending")


def save_pending_dkim(name, private, public, folder=PENDING_DKIM):
	folder = Path(folder)
	folder.mkdir(mode=0o700, parents=True, exist_ok=True)
	path = folder / f"{domain_name(name)}.json"
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda file, flags: os.open(file, flags, 0o600)) as stream:
		json.dump({"selector": DKIM_SELECTOR, "private": private, "public": public}, stream)
	os.replace(temporary, path)


def pending_dkim(name, folder=PENDING_DKIM):
	"""{selector, private, public, txt} of the key made ready for the domain, or None"""
	try:
		found = json.loads((Path(folder) / f"{domain_name(name)}.json").read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	if not isinstance(found, dict) or not found.get("private") or not found.get("public"):
		return None
	return {**found, "selector": found.get("selector") or DKIM_SELECTOR, "txt": dkim_txt(found["public"])}


def drop_pending_dkim(name, folder=PENDING_DKIM):
	try:
		(Path(folder) / f"{domain_name(name)}.json").unlink(missing_ok=True)
	except (OSError, ValueError):
		pass


def import_dkim(settings, name, private, selector=DKIM_SELECTOR, opener=None):
	"""A domain's DKIM key put in the place of the one it has (mailcow's import, overwriting it): mailcow signs its mail
	with it from then on"""
	call(settings, "POST", "add/dkim_import", {"domain": domain_name(name), "dkim_selector": selector, "private_key_file": private,
	                                            "overwrite_existing": 1}, opener=opener)


# ---- alias domains: another name of a domain with mailboxes here, mail to any of its addresses delivered to the same
# address of the domain (info@example.net to info@example.com). mailcow refuses one for a relay domain
def alias_domains(settings, target=None, opener=None):
	"""[{domain, target, active}], of one domain (target) or all"""
	found = [{"domain": str(item.get("alias_domain", "")).lower(), "target": str(item.get("target_domain", "")).lower(),
	          "active": int(item.get("active_int", item.get("active", 1)) or 0)}
	         for item in listed(call(settings, "GET", "get/alias-domain/all", opener=opener)) if isinstance(item, dict)]
	return [item for item in found if item["domain"] and (target is None or item["target"] == domain_name(target))]


def add_alias_domain(settings, alias, target, opener=None):
	"""An alias domain of target, with its DKIM key (Harbor's selector), which mailcow makes with it"""
	alias, target = domain_name(alias), domain_name(target)
	if alias == target:
		raise ValueError("An alias domain is another name than the domain itself.")
	call(settings, "POST", "add/alias-domain", {"alias_domain": alias, "target_domain": target, "active": 1,
	                                             "dkim_selector": DKIM_SELECTOR, "key_size": DKIM_BITS}, opener=opener)
	return alias


def delete_alias_domain(settings, alias, opener=None):
	"""An alias domain and its DKIM key (mailcow leaves the key when the alias domain goes)"""
	alias = domain_name(alias)
	call(settings, "POST", "delete/alias-domain", [alias], opener=opener)
	try:
		call(settings, "POST", "delete/dkim", [alias], opener=opener)
	except MailcowError:
		pass
	return alias


# ---- mailboxes and aliases
def mailbox_item(item):
	return {"address": item.get("username", ""), "local_part": item.get("local_part", ""), "name": item.get("name", ""),
	        "active": int(item.get("active_int", item.get("active", 1)) or 0), "quota_mb": mib(item.get("quota")),
	        "used_mb": mib(item.get("quota_used")), "messages": int(item.get("messages") or 0),
	        "percent": item.get("percent_in_use") if isinstance(item.get("percent_in_use"), int) else None,
	        # Its last login by any way mailcow keeps: a mail program (IMAP, SMTP, POP3), single sign-on, or webmail (SOGo)
	        "last_login": max(int(item.get(key) or 0) for key in ("last_imap_login", "last_smtp_login", "last_pop3_login", "last_sso_login", "last_sogo_login"))}


def mailboxes(settings, name, opener=None):
	found = listed(call(settings, "GET", f"get/mailbox/all/{urllib.parse.quote(domain_name(name))}", opener=opener))
	return sorted((mailbox_item(item) for item in found if isinstance(item, dict)), key=lambda item: item["address"])


def address(value, domain_of=None):
	"""An address checked, and in the domain asked for"""
	value = str(value or "").strip().lower()
	local, _, domain = value.rpartition("@")
	if not LOCAL_PART.fullmatch(local or "") or len(local) > 64:
		raise ValueError("That is not an address.")
	domain = domain_name(domain)
	if domain_of and domain != domain_name(domain_of):
		raise ValueError(f"The address is not in {domain_of}.")
	return f"{local}@{domain}"


def password(data, required=True):
	value = str(data.get("password") or "")
	if not value and not required:
		return ""
	if len(value) < 8 or len(value) > 256 or any(char in value for char in "\0\r\n"):
		raise ValueError("The password must be 8 to 256 characters.")
	return value


def add_mailbox(settings, domain, data, opener=None):
	name = domain_name(domain)
	local = str(data.get("local_part") or "").strip().lower()
	address(f"{local}@{name}")
	secret = password(data)
	call(settings, "POST", "add/mailbox", {"local_part": local, "domain": name, "name": str(data.get("name") or "").strip()[:255],
	                                       "password": secret, "password2": secret, "quota": whole(data.get("quota_mb"), 1, 100 * 1024 * 1024, "quota"),
	                                       "active": 1, "force_pw_update": 0}, opener=opener)
	return f"{local}@{name}"


def edit_mailbox(settings, mailbox, data, opener=None):
	attr = {}
	if "name" in data:
		attr["name"] = str(data.get("name") or "").strip()[:255]
	if data.get("quota_mb") not in (None, ""):
		attr["quota"] = whole(data.get("quota_mb"), 1, 100 * 1024 * 1024, "quota")
	if "active" in data:
		# 1 on, 2 its login turned off while its mail is still delivered, 0 off (no login, no mail): mailcow's own
		state = data.get("active")
		state = 1 if state is True else 0 if state is False else state
		if state not in (0, 1, 2):
			raise ValueError("Choose whether the mailbox is on, takes mail without a login, or is off.")
		attr["active"] = state
	secret = password(data, required=False)
	if secret:
		attr.update(password=secret, password2=secret)
	if not attr:
		raise ValueError("Nothing to change.")
	call(settings, "POST", "edit/mailbox", {"items": [mailbox], "attr": attr}, opener=opener)


def delete_mailbox(settings, mailbox, opener=None):
	call(settings, "POST", "delete/mailbox", [mailbox], opener=opener)


def aliases(settings, name, opener=None):
	found = listed(call(settings, "GET", f"get/alias/all/{urllib.parse.quote(domain_name(name))}", opener=opener))
	return sorted(({"id": item.get("id"), "address": item.get("address", ""), "goto": [part for part in str(item.get("goto") or "").split(",") if part],
	                "active": int(item.get("active_int", item.get("active", 1)) or 0)} for item in found if isinstance(item, dict)),
	              key=lambda item: item["address"])


def alias_fields(domain, data):
	"""An alias's address (its name before the @, empty for everything else) and where it goes, as mailcow keeps them"""
	name = domain_name(domain)
	local = str(data.get("local_part") or "").strip().lower()
	alias = f"@{name}" if local in ("", "*") else address(f"{local}@{name}")
	goto = list(dict.fromkeys(address(part).lower() for part in re.split(r"[\s,;]+", str(data.get("goto") or "")) if part))
	if not goto:
		raise ValueError("Give the address mail to it goes to.")
	return alias, ",".join(goto)


def add_alias(settings, domain, data, opener=None):
	alias, goto = alias_fields(domain, data)
	call(settings, "POST", "add/alias", {"address": alias, "goto": goto, "active": 1, "sogo_visible": 1, "sender_allowed": 1}, opener=opener)
	return alias


def edit_alias(settings, domain, alias_id, data, opener=None):
	"""An alias changed: its address and where it goes"""
	alias, goto = alias_fields(domain, data)
	call(settings, "POST", "edit/alias", {"items": [str(int(alias_id))], "attr": {"address": alias, "goto": goto}}, opener=opener)
	return alias


def delete_alias(settings, alias_id, opener=None):
	call(settings, "POST", "delete/alias", [str(int(alias_id))], opener=opener)



# ---- sync jobs: a mailbox's mail fetched from another IMAP server (imapsync, as mailcow runs it). A job names a sync
# source (the server: host, port, encryption, how it logs in) and the login there; a dry run (imapsync --dry) logs in
# and says what it would copy, and copies nothing
SYNC_ENCRYPTIONS = ("SSL", "TLS", "PLAIN")
SYNC_AUTHS = ("LOGIN", "PLAIN")
# The folders not fetched, to start with: spam and junk, and Gmail's labels that hold every message again (All Mail,
# Important, Starred), which a server of another kind seldom has
SYNC_EXCLUDE = "(?i)spam|(?i)junk|(?i)All.Mail|(?i)Important|(?i)Starred"
SYNC_INTERVAL = 60


def _flag(value):
	return 1 if str(value).strip().lower() in ("1", "true", "yes", "on") else 0


def sync_source_item(item):
	return {"id": int(item.get("id") or 0), "name": str(item.get("name") or ""), "description": str(item.get("description") or ""),
	        "host": str(item.get("host") or item.get("host1") or ""), "port": int(item.get("port") or item.get("port1") or 0),
	        "enc": str(item.get("enc") or item.get("enc1") or ""), "auth_type": str(item.get("auth_type") or ""),
	        "scope": str(item.get("scope") or ""), "active": _flag(item.get("active", 1))}


def sync_sources(settings, opener=None):
	found = listed(call(settings, "GET", "get/syncjob_source/all", opener=opener))
	return sorted((sync_source_item(item) for item in found if isinstance(item, dict)), key=lambda item: item["name"].lower())


def add_sync_source(settings, data, opener=None):
	"""A sync source for every mailbox (scope all): its id, the one there already where the same server is one"""
	host = str(data.get("host") or "").strip().lower().rstrip(".")
	if not HOST.fullmatch(host) or len(host) > 253:
		raise ValueError("Give the IMAP server's name, such as imap.example.com.")
	port = whole(data.get("port") or 993, 1, 65535, "port")
	enc = str(data.get("enc") or "SSL").upper()
	if enc not in SYNC_ENCRYPTIONS:
		raise ValueError("Choose SSL, STARTTLS or none.")
	auth = str(data.get("auth_type") or "LOGIN").upper()
	if auth not in SYNC_AUTHS:
		raise ValueError("Choose how it logs in: LOGIN or PLAIN.")
	same = next((item for item in sync_sources(settings, opener) if (item["host"], item["port"], item["enc"]) == (host, port, enc)), None)
	if same:
		return same["id"]
	name = str(data.get("name") or host).strip()[:100] or host
	call(settings, "POST", "add/syncjob_source", {"name": name, "description": "Made by Harbor", "host": host, "port": port, "enc": enc,
	                                              "auth_type": auth, "verify_cert": 1, "scope": "all", "active": 1}, opener=opener)
	made = next((item for item in sync_sources(settings, opener) if (item["host"], item["port"], item["enc"]) == (host, port, enc)), None)
	if not made:
		raise MailcowError("mailcow took the sync source, but it is not in its list.")
	return made["id"]


def sync_job_item(item, log=False):
	found = {"id": int(item.get("id") or 0), "mailbox": str(item.get("user2") or ""), "user1": str(item.get("user1") or ""),
	         "source_id": int(item.get("source_id") or 0), "source_name": str(item.get("source_name") or ""),
	         "source_host": str(item.get("source_host") or item.get("host1") or ""), "dry": _flag(item.get("dry")),
	         "active": _flag(item.get("active")), "running": _flag(item.get("is_running")), "last_run": str(item.get("last_run") or ""),
	         # Not run yet: None; then whether imapsync ended well, and its exit code
	         "success": None if item.get("success") in (None, "") else _flag(item.get("success")),
	         "exit_status": str(item.get("exit_status") or ""), "mins_interval": int(item.get("mins_interval") or 0),
	         "exclude": str(item.get("exclude") or "")}
	if log:
		found["log"] = str(item.get("log") or item.get("returned_text") or "")
	return found


def sync_jobs(settings, name, opener=None):
	"""A domain's sync jobs, without their logs"""
	domain = domain_name(name)
	found = listed(call(settings, "GET", "get/syncjobs/all/no_log", opener=opener))
	jobs = [sync_job_item(item) for item in found if isinstance(item, dict)]
	return sorted((job for job in jobs if job["mailbox"].rpartition("@")[2] == domain), key=lambda job: (job["mailbox"], job["id"]))


def sync_job(settings, mailbox, job_id, opener=None):
	"""One of a mailbox's jobs, with the log of its last run"""
	found = listed(call(settings, "GET", f"get/syncjobs/{urllib.parse.quote(mailbox)}", opener=opener))
	job = next((sync_job_item(item, log=True) for item in found if isinstance(item, dict) and int(item.get("id") or 0) == int(job_id)), None)
	if not job or job["mailbox"] != mailbox:
		raise ValueError("No such sync job.")
	return job


def sync_totals(log):
	"""What a run is to copy, by its last log (the dry run's, kept while the next one runs: mailcow writes a run's log
	when it ends): {total, before} or None. total: what the dry run would have copied (its Messages transferred, "could
	be N without --dry mode"), else the messages on the other server not here; before: the messages here as it began,
	each folder's once"""
	log = log or ""
	could = re.search(r"Messages transferred\s*:\s*\d+\s*\(could be (\d+) without --dry mode\)", log)
	missing = re.search(r"Messages found in host1 not in host2\s*:\s*(\d+)", log)
	if not could and not missing:
		return None
	here = {}
	for folder, count in re.findall(r"Host2: folder \[(.*?)\] has (\d+) messages in total", log):
		here.setdefault(folder, int(count))
	return {"total": int((could or missing)[1]), "before": sum(here.values())}


def sync_progress(totals, mailbox):
	"""A running job's progress, about: the messages the mailbox has gained since its last run began against what that
	run found to copy. Without a log to go by, only what the mailbox has now"""
	now = {"messages_now": int(mailbox.get("messages") or 0), "mb_now": int(mailbox.get("used_mb") or 0)}
	if not totals:
		return now
	total = totals["total"]
	done = min(total, max(0, now["messages_now"] - totals["before"]))
	return {**now, "done": done, "total": total, "percent": round(done * 100 / total) if total else 100}


def sync_login(data):
	user = str(data.get("user1") or "").strip()
	if not user or len(user) > 255 or any(char in user for char in "\0\r\n"):
		raise ValueError("Give the login on the other server, mostly the address there.")
	return user


def sync_exclude(data):
	"""The folders left out, as a regular expression (imapsync --exclude): the one to start with where none is given. A
	/ escaped, as mailcow checks the pattern between two of them"""
	value = str(data.get("exclude") if data.get("exclude") is not None else SYNC_EXCLUDE).strip()
	if len(value) > 500 or any(char in value for char in "\0\r\n"):
		raise ValueError("The folders left out: one line, at most 500 characters.")
	return re.sub(r"(?<!\\)/", r"\/", value)


def sync_password(data, required=True):
	value = str(data.get("password1") or "")
	if not value and not required:
		return ""
	if not value or len(value) > 256 or any(char in value for char in "\0\r\n"):
		raise ValueError("Give the password on the other server.")
	return value


def add_sync_job(settings, mailbox, data, opener=None):
	"""A job that fetches the mailbox's mail from the source: a dry run to start with (dry), on (active), every hour
	after its first run; its id"""
	source = int(data.get("source_id") or 0)
	chosen = next((item for item in sync_sources(settings, opener) if item["id"] == source), None)
	if not chosen:
		raise ValueError("Choose the server the mail is fetched from.")
	# A source that logs in by OAuth (Microsoft 365, made in mailcow) takes no password
	oauth = chosen["auth_type"].upper() == "XOAUTH2"
	call(settings, "POST", "add/syncjob", {
		"username": mailbox, "source_id": source, "user1": sync_login(data), **({} if oauth else {"password1": sync_password(data)}),
		"mins_interval": whole(data.get("mins_interval") or SYNC_INTERVAL, 1, 43800, "interval"), "subfolder2": "",
		"exclude": sync_exclude(data), "maxage": 0, "maxbytespersecond": 0, "timeout1": 600, "timeout2": 600,
		"automap": 1, "delete2duplicates": 1, "skipcrossduplicates": 0, "subscribeall": 1, "delete1": 0, "delete2": 0,
		# Always a dry run first: its log tells how much there is, which the real run's progress is told by
		"custom_params": [], "dry": 1, "active": 1}, opener=opener)
	jobs = [job for job in sync_jobs(settings, mailbox.rpartition("@")[2], opener) if job["mailbox"] == mailbox and job["source_id"] == source]
	return max((job["id"] for job in jobs), default=0)


def edit_sync_job(settings, job_id, data, opener=None):
	"""A job changed: on or off, a dry run or the real one, its login; run (now: its last run forgotten, so the runner
	takes it at once, and put first in its queue)"""
	attr = {}
	for key in ("active", "dry"):
		if key in data:
			attr[key] = _flag(1 if data[key] is True else 0 if data[key] is False else data[key])
	if data.get("user1"):
		attr["user1"] = sync_login(data)
	if "exclude" in data:
		attr["exclude"] = sync_exclude(data)
	if data.get("mins_interval"):
		attr["mins_interval"] = whole(data.get("mins_interval"), 1, 43800, "interval")
	secret = sync_password(data, required=False)
	if secret:
		attr["password1"] = secret
	if data.get("run"):
		attr["last_run"] = "now"
		attr["success"] = "none"
	if not attr:
		raise ValueError("Nothing to change.")
	call(settings, "POST", "edit/syncjob", {"items": [str(int(job_id))], "attr": attr}, opener=opener)
	if data.get("run"):
		try:
			call(settings, "POST", "edit/syncjob/run_next", {"items": [str(int(job_id))]}, opener=opener)
		except MailcowError:
			pass


def delete_sync_job(settings, job_id, opener=None):
	call(settings, "POST", "delete/syncjob", [str(int(job_id))], opener=opener)

# ---- the DNS a domain needs, as mailcow's own DNS check asks for it (data/web/inc/ajax/dns_diagnostics.php): with its
# standard ports only MX, autodiscover and autoconfig, the autodiscover SRV record, SPF, DMARC and DKIM
def wanted_records(host, name, key=None, relay="", pending=None, include=""):
	"""[{kind, type, name, content | data, priority, what}], what the domain needs on the mailcow server host. A relay
	domain's mail is delivered to its own mail server: its MX and autodiscover stay there, and it needs only what lets
	the mailcow server send its mail (SPF, DKIM and DMARC)"""
	found = [
		{"kind": "mx", "type": "MX", "name": name, "content": host, "priority": 10, "what": "Where mail to the domain is delivered"},
		{"kind": "autodiscover", "type": "CNAME", "name": f"autodiscover.{name}", "content": host, "what": "Outlook and phones find the server"},
		{"kind": "autoconfig", "type": "CNAME", "name": f"autoconfig.{name}", "content": host, "what": "Thunderbird finds the server"},
		{"kind": "srv", "type": "SRV", "name": f"_autodiscover._tcp.{name}", "data": {"priority": 0, "weight": 1, "port": 443, "target": host},
		 "content": f"0 1 443 {host}", "what": "Autodiscover's service record"},
		# SPF lets the mailcow server send: through the shared SPF record beside it where there is one (include, see
		# spf_include: the server's address then changed in one place), else by mx where the domain's mail comes here, by
		# its name for a relay domain (whose MX is its own mail server)
		{"kind": "spf", "type": "TXT", "name": name, "host": host, "what": "SPF: which servers send the domain's mail",
		 **({"content": f"v=spf1 include:{include} -all", "allow": f"include:{include}"} if include
		    else {"content": SPF, "allow": "mx"} if not relay else {"content": f"v=spf1 a:{host} ~all", "allow": f"a:{host}"})},
		{"kind": "dmarc", "type": "TXT", "name": f"_dmarc.{name}", "content": DMARC, "what": "DMARC: what a receiver does with mail that fails SPF and DKIM"},
	]
	if relay:
		found = [item for item in found if item["kind"] in ("spf", "dmarc")]
	if key:
		found.append({"kind": "dkim", "type": "TXT", "name": f"{key['selector']}._domainkey.{name}", "content": key["txt"], "what": "DKIM: the key the domain's mail is signed with"})
	# A new key made ready (pending_dkim): its record wanted beside the old one, which mailcow still signs with
	if pending and (not key or key["selector"] != pending["selector"]):
		found.append({"kind": "dkim_new", "type": "TXT", "name": f"{pending['selector']}._domainkey.{name}", "content": pending["txt"],
		              "what": "DKIM: the new key, signed with once it is switched to"})
	return found


# The shared SPF record beside the mail server, found once an hour
SPF_INCLUDE = {"host": "", "until": 0, "found": ""}


def spf_include(host, resolver=None, now=None, chosen=""):
	"""The shared SPF record beside the mailcow server (_spf.example.com for mail.example.com, or under a domain above
	it), where there is one that lets the server send: each domain's SPF includes it then, so a new address of the
	server is changed there alone. "" where there is none. One chosen in the server's settings is that one"""
	if chosen:
		return chosen
	now = now or time.time()
	if SPF_INCLUDE["host"] == host and SPF_INCLUDE["until"] > now:
		return SPF_INCLUDE["found"]
	resolver = resolver or Resolver()
	labels = host.split(".")
	found = ""
	for index in range(1, len(labels) - 1):
		name = "_spf." + ".".join(labels[index:])
		if any(flat(record).startswith("v=spf1") and spf_allows(record, {"host": host, "allow": ""}, resolver) for record in resolver.txt(name)):
			found = name
			break
	SPF_INCLUDE.update(host=host, until=now + 3600, found=found)
	return found


def check_spf_include(name, host, resolver=None):
	"""A shared SPF record chosen in the settings: it is there, and lets the server send (else a ValueError that says)"""
	resolver = resolver or Resolver()
	records = [record for record in resolver.txt(name) if flat(record).startswith("v=spf1")]
	if not records:
		raise ValueError(f"{name} has no SPF record in public DNS: make it first, such as v=spf1 a:{host} -all.")
	if not any(spf_allows(record, {"host": host, "allow": ""}, resolver) for record in records):
		raise ValueError(f"{name} does not let {host} send: put a:{host} in it, or choose another.")


def flat(text):
	"""A TXT record's text as compared: without its quotes and the spaces Cloudflare puts between its parts"""
	return re.sub(r'"\s*"', "", str(text or "")).strip('"').replace(" ", "").lower()


# Asked where this server's own resolver gives the mail server an inside address
PUBLIC_RESOLVER = "1.1.1.1"


class Resolver:
	"""What SPF needs looked up: the mailcow server's addresses, and the SPF record of a domain it includes (dig, through
	this server's resolver)"""

	def __init__(self, run=None):
		self.run = run

	def addresses(self, host):
		"""The server's addresses as the world sees them (dig, as SPF is checked): not /etc/hosts, which may give the
		mail server its inside address (10.10.10.100) where its SPF names the outside one. systemd-resolved answers dig
		from /etc/hosts too: an inside address is asked for again at a public resolver. The system's own lookup only
		where dig answers nothing"""
		import ipaddress
		import socket

		def ask(*server):
			found = set()
			for kind in ("A", "AAAA"):
				for line in self.lookup(kind, host, *server):
					try:
						found.add(ipaddress.ip_address(line))
					except ValueError:
						continue
			return found
		found = ask()
		if any(not address.is_global for address in found):
			found = ask(PUBLIC_RESOLVER) or found
		if found:
			return {str(address) for address in found}
		try:
			return {info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
		except (OSError, UnicodeError):
			return set()

	def lookup(self, kind, name, server=""):
		import subprocess
		try:
			result = (self.run or subprocess.run)(["dig", "+short", "+time=3", "+tries=1", *([f"@{server}"] if server else []), kind, name], capture_output=True, text=True, timeout=10)
		except (OSError, subprocess.SubprocessError):
			return []
		return [line.strip() for line in result.stdout.splitlines() if line.strip()]

	def txt(self, name):
		return self.lookup("TXT", name)


def spf_allows(text, item, resolver, seen=None):
	"""Whether an SPF record lets the mailcow server send: by mx (where the domain's mail comes to it), by its name, by
	an ip4 or ip6 range its address is in, or through an include or redirect that does (followed, at most ten lookups as
	SPF itself allows)"""
	import ipaddress
	seen = seen if seen is not None else set()
	host = item["host"]
	addresses = getattr(resolver, "_found", None)
	if addresses is None and resolver:
		addresses = resolver._found = {ipaddress.ip_address(address) for address in resolver.addresses(host)}
	addresses = addresses or set()
	for word in flat_text(text).lower().split()[1:]:
		qualifier, word = (word[0], word[1:]) if word[:1] in "+-~?" else ("+", word)
		if qualifier != "+":
			continue
		mechanism, _, value = word.partition(":") if ":" in word else word.partition("=")
		if mechanism == "mx" and not value and item["allow"] == "mx":
			return True
		if mechanism == "a" and value.rstrip(".") == host:
			return True
		if mechanism in ("ip4", "ip6") and value:
			try:
				network = ipaddress.ip_network(value, strict=False)
			except ValueError:
				continue
			if any(address in network for address in addresses):
				return True
		if mechanism in ("include", "redirect") and value and resolver and len(seen) < 10 and value not in seen:
			seen.add(value)
			for record in resolver.txt(value):
				if flat(record).startswith("v=spf1") and spf_allows(record, item, resolver, seen):
					return True
	return False


def spf_addresses_named(text, item, resolver):
	"""The server's own addresses an SPF record names itself (ip4:185.150.199.46), not by a range or through an include:
	those Harbor can say by the server's name (item["allow"]), so a new address of the server needs no change in it.
	Where Harbor writes the shared SPF record (include:_spf.example.com), the server by its own name (a:mail.example.com)
	too: the include is then the one place its senders are kept"""
	import ipaddress
	addresses = getattr(resolver, "_found", None) if resolver else set()
	if addresses is None:
		addresses = resolver._found = {ipaddress.ip_address(address) for address in resolver.addresses(item["host"])}
	shared = item.get("allow", "").lower().startswith("include:")
	found = []
	for word in flat_text(text).split()[1:]:
		qualifier, bare = (word[0], word[1:]) if word[:1] in "+-~?" else ("+", word)
		mechanism, _, value = bare.partition(":")
		if qualifier == "+" and shared and mechanism.lower() == "a" and value.rstrip(".").lower() == item["host"].lower():
			found.append(word)
			continue
		if qualifier != "+" or mechanism.lower() not in ("ip4", "ip6") or not value:
			continue
		try:
			network = ipaddress.ip_network(value, strict=False)
		except ValueError:
			continue
		if network.num_addresses == 1 and network.network_address in addresses:
			found.append(word)
	return found


def spf_named(text, words, allow):
	"""An SPF record with the server's addresses (words) taken out and its name (allow) after v=spf1 in their place,
	where it is not there already: every other sender and its all kept as they are"""
	parts = [word for word in flat_text(text).split() if word not in words]
	if not any(word.lower().lstrip("+") == allow.lower() for word in parts[1:]):
		parts.insert(1, allow)
	return " ".join(parts)


def flat_text(text):
	"""A TXT record's text as it reads: its parts joined, without the quotes"""
	return re.sub(r'"\s*"', "", str(text or "")).strip().strip('"')


def dkim_key(text):
	"""What makes two DKIM records the same: their key (p) and its type (k, rsa when not said). Tags such as t=s and
	s=email, and the spaces and quotes between the parts, do not"""
	tags = {}
	for part in flat_text(text).split(";"):
		name, _, value = part.partition("=")
		tags[name.strip().lower()] = re.sub(r"\s+", "", value)
	return (tags.get("k") or "rsa").lower(), tags.get("p", "")


def check_records(wanted, current, resolver=None):
	"""Each wanted record with its state against the domain's records now: ok, missing or differs (with what is there).
	An SPF record that has other senders keeps them: ok when it lets the mailcow server send (spf_allows)"""
	checked = []
	for item in wanted:
		extra = {}
		same = [record for record in current if ascii_host(record["name"]) == ascii_host(item["name"])]
		if item["kind"] == "mx":
			there = [record for record in same if record["type"] == "MX"]
			ok = any(record["content"].rstrip(".").lower() == item["content"] for record in there)
		elif item["type"] == "CNAME":
			there = [record for record in same if record["type"] in ("CNAME", "A", "AAAA")]
			ok = any(record["type"] == "CNAME" and record["content"].rstrip(".").lower() == item["content"] for record in there)
		elif item["kind"] == "srv":
			there = [record for record in same if record["type"] == "SRV"]
			ok = any((record.get("data") or {}).get("target", "").rstrip(".").lower() == item["data"]["target"]
			         and int((record.get("data") or {}).get("port") or 0) == 443 for record in there)
		elif item["kind"] == "spf":
			there = [record for record in same if record["type"] == "TXT" and flat(record["content"]).startswith("v=spf1")]
			ok = any(spf_allows(record["content"], item, resolver) for record in there)
			# Right, but by the server's address: said, so it can be put by its name (where Harbor keeps the DNS)
			for record in there if ok else []:
				named = spf_addresses_named(record["content"], item, resolver)
				if named:
					# And the record as it had better be: shown, and sent on where Harbor does not keep the DNS
					extra = {"by_address": named, "by_address_id": record["id"], "better": spf_named(record["content"], named, item["allow"])}
					break
		elif item["kind"] == "dmarc":
			there = [record for record in same if record["type"] == "TXT" and flat(record["content"]).startswith("v=dmarc1")]
			ok = bool(there)
		else:
			there = [record for record in same if record["type"] == "TXT" and flat(record["content"]).startswith("v=dkim1")]
			ok = any(dkim_key(record["content"]) == dkim_key(item["content"]) for record in there)
		checked.append({**item, **extra, "state": "ok" if ok else "differs" if there else "missing",
		                "current": [{"id": record["id"], "type": record["type"], "content": record["content"]} for record in there]})
	return checked


def record_body(item, current=None):
	"""What Cloudflare is sent to make (or, with the record there, change) a wanted record: DNS only, TTL auto. An SPF
	record there gets mx added and keeps its other senders"""
	if item["kind"] == "srv":
		return {"type": "SRV", "name": item["name"], "ttl": 1, "data": item["data"]}
	content = item["content"]
	if item["kind"] == "spf" and current:
		# One there keeps its other senders: what lets this server send is put in after v=spf1
		words = current["content"].replace('" "', "").strip('"').split()
		content = " ".join([words[0], item["allow"], *words[1:]])
	body = {"type": item["type"], "name": item["name"], "content": f'"{content}"' if item["type"] == "TXT" else content, "ttl": 1}
	if item["type"] == "MX":
		body["priority"] = item["priority"]
	if item["type"] == "CNAME":
		body["proxied"] = False
	return body


# ---- Rspamd, mailcow's spam filter: what it has scanned and done, and the latest messages it scanned
RSPAMD_ACTIONS = ("no action", "greylist", "add header", "rewrite subject", "soft reject", "reject")


# How many messages Rspamd keeps in its history (mailcow's history_redis.conf: nrows = 1000)
RSPAMD_KEPT = 1000


def rspamd_subject(subject):
	"""A subject as it was sent: Rspamd keeps a quote in it escaped (\\"Personlig kalender\\" from SOGo)"""
	return str(subject or "").replace('\\"', '"')


# The symbol Harbor's module on the mail server adds (harbor/server/mail_server.py): its option is the address of the
# visitor who filled in a website's form, from the X-Visitor-IP header the site adds
RSPAMD_VISITOR = "VNS_VISITOR_IP"


def rspamd_visitor(symbols):
	"""The visitor's address a message's symbols hold, or "": only one that is an address"""
	options = (symbols.get(RSPAMD_VISITOR) or {}).get("options") if isinstance(symbols.get(RSPAMD_VISITOR), dict) else None
	if not isinstance(options, list) or not options:
		return ""
	try:
		return str(ipaddress.ip_address(str(options[0]).strip()))
	except ValueError:
		return ""


def rspamd_visitor_key(ip):
	"""The visitor as Harbor blocks and counts it: an IPv4 address as it is, an IPv6 one as its /64 (its own addresses
	change by themselves within it)"""
	if not ip:
		return ""
	found = ipaddress.ip_address(ip)
	return ip if found.version == 4 else str(ipaddress.ip_network(f"{ip}/64", strict=False))


def rspamd_rules(symbols):
	"""Harbor's rules that a message met: [{"id", "action"}], block (it was refused) or watch (it would have been)"""
	found = []
	for symbol, action in (("VNS_RULE_BLOCKED", "block"), ("VNS_RULE_WATCH", "watch")):
		options = (symbols.get(symbol) or {}).get("options") if isinstance(symbols.get(symbol), dict) else None
		for option in options if isinstance(options, list) else []:
			if re.fullmatch(r"[a-z0-9-]{1,32}", str(option)):
				found.append({"id": str(option), "action": action})
	# Refused as the visitor was blocked by a rule before: that rule's block too
	blocked = symbols.get("VNS_VISITOR_BLOCKED")
	for option in (blocked.get("options") if isinstance(blocked, dict) and isinstance(blocked.get("options"), list) else []):
		match = re.fullmatch(r"rule ([a-z0-9-]{1,32})", str(option))
		if match and not any(each["id"] == match.group(1) for each in found):
			found.append({"id": match.group(1), "action": "block"})
	return found


def rspamd_rule_counts(symbols):
	"""Harbor's rules that counted a message, and how far: [{"id", "n", "count", "series"}] (VNS_RULE_COUNT; series,
	the same message or visitor counted again, from module 5)"""
	found = []
	counted = symbols.get("VNS_RULE_COUNT")
	for option in (counted.get("options") if isinstance(counted, dict) and isinstance(counted.get("options"), list) else []):
		match = re.fullmatch(r"([a-z0-9-]{1,32}):(\d{1,7})/(\d{1,4})(?::([0-9a-f]{8}))?", str(option))
		if match:
			found.append({"id": match.group(1), "n": int(match.group(2)), "count": int(match.group(3)), "series": match.group(4) or ""})
	return found


def rspamd(settings, count=100, opener=None, action=None):
	"""{version, uptime, scanned, spam, ham, learned, actions: {action: n}, kept: {action: n}, history: [message],
	searched}, newest first. All Rspamd keeps is read, so kept says how many of each there are to show; history is the
	latest count of them, or with an action every one it did so (searched: how many were looked through)"""
	if action is not None and action not in RSPAMD_ACTIONS:
		raise ValueError("Not an action of Rspamd.")
	stats = call(settings, "GET", "get/logs/rspamd-stats", opener=opener)
	stats = stats if isinstance(stats, dict) else {}
	actions = stats.get("actions") if isinstance(stats.get("actions"), dict) else {}
	history = []
	for item in listed(call(settings, "GET", f"get/logs/rspamd-history/{RSPAMD_KEPT}", opener=opener)):
		if not isinstance(item, dict):
			continue
		symbols = item.get("symbols") if isinstance(item.get("symbols"), dict) else {}
		# What weighed most, either way: the symbols with the largest scores
		weighed = sorted(({"name": name, "score": round(float((value or {}).get("score") or 0), 2)} for name, value in symbols.items()),
		                 key=lambda symbol: -abs(symbol["score"]))
		rcpt = item.get("rcpt_mime") or item.get("rcpt_smtp") or []
		history.append({"time": int(item.get("unix_time") or 0), "action": str(item.get("action") or ""),
		                "score": round(float(item.get("score") or 0), 2), "required": round(float(item.get("required_score") or 0), 2),
		                "from": str(item.get("sender_mime") or item.get("sender_smtp") or ""), "to": rcpt if isinstance(rcpt, list) else [str(rcpt)],
		                "subject": rspamd_subject(item.get("subject")), "ip": str(item.get("ip") or ""), "user": str(item.get("user") or ""),
		                "size": int(item.get("size") or 0), "visitor_ip": rspamd_visitor(symbols), "visitor_key": rspamd_visitor_key(rspamd_visitor(symbols)),
		                "visitor_blocked": "VNS_VISITOR_BLOCKED" in symbols or "VNS_RULE_BLOCKED" in symbols, "rules": rspamd_rules(symbols), "rule_counts": rspamd_rule_counts(symbols), "newsletter": "VNS_NEWSLETTER" in symbols,
		                "symbols": [symbol for symbol in weighed if symbol["score"]][:8]})
	searched = len(history)
	kept = {name: sum(1 for item in history if item["action"] == name) for name in RSPAMD_ACTIONS}
	history = [item for item in history if item["action"] == action] if action else history[:int(count)]
	return {"searched": searched, "kept": kept, "version": stats.get("version", ""), "uptime": int(stats.get("uptime") or 0), "scanned": int(stats.get("scanned") or 0),
	        "spam": int(stats.get("spam_count") or 0), "ham": int(stats.get("ham_count") or 0), "learned": int(stats.get("learned") or 0),
	        "actions": {action: int(actions.get(action) or 0) for action in RSPAMD_ACTIONS}, "history": history}


def rspamd_clear(settings, password, opener=None):
	"""Rspamd started afresh as Harbor shows it: its latest messages emptied (historyreset), and what it did and its
	counts set to nought (statreset), through mailcow's /rspamd/ with the password of Rspamd's own UI, as mailcow's
	API has no way to do it. What it has learned (Bayes, fuzzy) stays"""
	for endpoint in ("historyreset", "statreset"):
		request = urllib.request.Request(f"https://{settings['host']}/rspamd/{endpoint}", method="POST", data=b"",
		                                 headers={"Password": password, "Accept": "application/json", "User-Agent": "Harbor"})
		try:
			with _open(settings, request, opener) as response:
				response.read()
		except urllib.error.HTTPError as error:
			if error.code in (401, 403):
				raise RspamdPasswordError("Rspamd did not take the password: use the one of Rspamd's own UI (mailcow, Configuration, Rspamd UI).") from None
			raise MailcowError(f"Rspamd answered {error.code}.") from None
		except OSError as error:
			raise MailcowError(f"Rspamd was not reached: {error}") from None


def public_records(wanted, run=None):
	"""What public DNS says now of the names wanted (dig, through this server's resolver), as Cloudflare's records are
	given: a domain whose DNS is kept elsewhere is checked the same way. None where dig cannot be run"""
	import subprocess

	def ask(name, kind):
		try:
			result = (run or subprocess.run)(["dig", "+short", "+time=3", "+tries=1", kind, name], capture_output=True, text=True, timeout=10)
		except (OSError, subprocess.SubprocessError):
			return None
		return [line.strip() for line in result.stdout.splitlines() if line.strip() and not line.startswith(";")]
	found = []
	asked = set()
	for item in wanted:
		kinds = ("CNAME", "A") if item["type"] == "CNAME" else (item["type"],)
		for kind in kinds:
			if (item["name"], kind) in asked:
				continue
			asked.add((item["name"], kind))
			lines = ask(item["name"], kind)
			if lines is None:
				return None
			for line in lines:
				# dig follows a CNAME when asked for A: only an address is the A record's own
				if kind == "A" and not re.fullmatch(r"[0-9.]+", line):
					continue
				record = {"id": "", "type": kind, "name": item["name"], "content": line.rstrip(".")}
				if kind == "MX":
					record["content"] = line.split()[-1].rstrip(".")
				if kind == "SRV":
					parts = line.split()
					if len(parts) != 4:
						continue
					record["data"] = {"priority": int(parts[0]), "weight": int(parts[1]), "port": int(parts[2]), "target": parts[3].rstrip(".")}
				found.append(record)
	return found


# ---- the mail server's day to day (Mail, Mail server): its queue, quarantine, logs, bans, rate limits and spam filter

QUEUE_ACTIONS = ("deliver", "hold", "unhold", "delete")
QUARANTINE_ACTIONS = ("release", "learnham", "learnspam", "delete")
LOGS = ("postfix", "dovecot", "rspamd-history", "sogo", "netfilter", "acme", "watchdog", "api", "ratelimited", "autodiscover")
FRAMES = ("s", "m", "h", "d")
QUEUE_ID = re.compile(r"[0-9A-Za-z]{6,20}")


def _ids(given, pattern):
	ids = [str(item) for item in (given if isinstance(given, list) else [given]) if pattern.fullmatch(str(item))]
	if not ids:
		raise ValueError("Choose what to do it to.")
	return ids[:500]


def queue(settings, opener=None):
	"""Postfix's queue: what waits to go out, and why. [{id, queue, arrived, size, sender, recipients: [{address, reason}]}]"""
	found = []
	for item in listed(call(settings, "GET", "get/mailq/all", opener=opener)):
		if not isinstance(item, dict):
			continue
		found.append({"id": str(item.get("queue_id") or ""), "queue": str(item.get("queue_name") or ""), "arrived": int(item.get("arrival_time") or 0),
		              "size": int(item.get("message_size") or 0), "sender": str(item.get("sender") or ""),
		              "recipients": [recipient for recipient in map(_queued_to, item.get("recipients") or []) if recipient], "subject": ""})
	found.sort(key=lambda item: item["arrived"], reverse=True)
	# The subject is not in the queue's listing: read from each mail itself (postcat), the newest QUEUE_SUBJECTS of them,
	# a few at a time; one that cannot be read has none
	def subject(item):
		try:
			return queued_subject(settings, item["id"], opener=opener)
		except MailcowError:
			return ""
	ids = [item for item in found if QUEUE_ID.fullmatch(item["id"])][:QUEUE_SUBJECTS]
	if ids:
		with ThreadPoolExecutor(max_workers=6) as pool:
			for item, text in zip(ids, pool.map(subject, ids)):
				item["subject"] = text
	return found


QUEUE_ID = re.compile(r"[0-9A-Za-z]{5,32}")
QUEUE_SUBJECTS = 50


def queued_subject(settings, queue_id, opener=None):
	"""A queued mail's subject, decoded (=?utf-8?B?...?=), from its headers as Postfix's postcat shows them"""
	return subject_of(call(settings, "GET", f"get/postcat/{queue_id}", opener=opener, text=True))


def subject_of(postcat):
	"""The Subject header of postcat's output: the headers after its MESSAGE CONTENTS line, up to the first empty one"""
	lines = postcat.splitlines()
	start = next((index + 1 for index, line in enumerate(lines) if line.startswith("*** MESSAGE CONTENTS")), None)
	if start is None:
		return ""
	end = next((index for index in range(start, len(lines)) if not lines[index].strip() or lines[index].startswith("***")), len(lines))
	value = HeaderParser().parsestr("\n".join(lines[start:end]) + "\n\n").get("Subject") or ""
	try:
		return " ".join(str(make_header(decode_header(value))).split())[:300]
	except (ValueError, LookupError):
		return " ".join(value.split())[:300]


def _queued_to(recipient):
	"""One a queued mail goes to, {address, reason}: as Postfix gives it, or as mailcow's API does, one text
	"address (why it waits)" (data/web/inc/functions.mailq.inc.php)"""
	if isinstance(recipient, dict):
		return {"address": str(recipient.get("address") or ""), "reason": str(recipient.get("delay_reason") or "")}
	if not isinstance(recipient, str) or not recipient.strip():
		return None
	address, _, reason = recipient.strip().partition(" (")
	return {"address": address, "reason": reason[:-1] if reason.endswith(")") else reason}


def queue_action(settings, action, ids=None, opener=None):
	"""Messages in the queue sent now, held, let go again or deleted; or, without ids, the whole queue sent now (flush)"""
	if action == "flush":
		return call(settings, "POST", "edit/mailq", {"items": [], "attr": {"action": "flush"}}, opener=opener)
	if action not in QUEUE_ACTIONS:
		raise ValueError("Not something done to a queued message.")
	ids = _ids(ids, QUEUE_ID)
	if action == "delete":
		return call(settings, "POST", "delete/mailq", ids, opener=opener)
	return call(settings, "POST", "edit/mailq", {"items": ids, "attr": {"action": action}}, opener=opener)


def quarantine(settings, opener=None):
	"""What Rspamd held back: [{id, sender, recipient, subject, score, action, virus, created}]"""
	found = []
	for item in listed(call(settings, "GET", "get/quarantine/all", opener=opener)):
		if not isinstance(item, dict):
			continue
		found.append({"id": str(item.get("id") or ""), "sender": str(item.get("sender") or ""), "recipient": str(item.get("rcpt") or ""),
		              "subject": str(item.get("subject") or ""), "score": item.get("score"), "action": str(item.get("action") or ""),
		              "virus": bool(int(item.get("virus_flag") or 0)), "created": int(item.get("created") or 0)})
	return sorted(found, key=lambda item: item["created"], reverse=True)


def quarantine_action(settings, action, ids, opener=None):
	"""Held messages released to their recipient, taught to Rspamd as ham or spam, or deleted"""
	if action not in QUARANTINE_ACTIONS:
		raise ValueError("Not something done to a held message.")
	ids = _ids(ids, re.compile(r"[0-9]{1,12}"))
	if action == "delete":
		return call(settings, "POST", "delete/qitem", ids, opener=opener)
	return call(settings, "POST", "edit/qitem", {"items": ids, "attr": {"action": action}}, opener=opener)


def logs(settings, kind, count=300, opener=None):
	"""One of mailcow's logs, newest first: [{time, program, priority, message}]"""
	if kind not in LOGS or kind == "rspamd-history":
		raise ValueError("Not one of mailcow's logs.")
	found = []
	for item in listed(call(settings, "GET", f"get/logs/{kind}/{max(1, min(int(count), 2000))}", opener=opener)):
		if not isinstance(item, dict):
			continue
		program, priority, message = str(item.get("program") or kind), str(item.get("priority") or ""), str(item.get("message") or "")
		# The watchdog's (a service's health) and the API's (a call) have no message of their own: one made of theirs
		if kind == "watchdog" and item.get("service"):
			level = int(float(item.get("lvl") or 0))
			program = str(item["service"])
			message = f"{program}: {level} % healthy ({item.get('hpnow', '?')} of {item.get('hptotal', '?')})"
			priority = "info" if level >= 100 else "warn" if level >= 50 else "err"
		elif kind == "api" and item.get("uri"):
			message = f"{item.get('method', '')} {item['uri']} from {item.get('remote', '?')}".strip()
		found.append({"time": int(float(item.get("time") or 0)), "program": program, "priority": priority, "message": message})
	return sorted(found, key=lambda item: item["time"], reverse=True)


def bans(settings, opener=None):
	"""Fail2ban (mailcow's netfilter): its settings, who is banned now, and the networks never banned or always banned"""
	found = call(settings, "GET", "get/fail2ban", opener=opener)
	found = found if isinstance(found, dict) else {}
	lines = lambda value: [line.strip() for line in re.split(r"[\s,]+", str(value or "")) if line.strip()]
	active = []
	for item in found.get("active_bans") or []:
		if isinstance(item, dict):
			active.append({"network": str(item.get("network") or item.get("ip") or ""), "until": str(item.get("banned_until") or ""),
			               "queued": bool(item.get("queued_for_unban"))})
	return {"ban_time": int(found.get("ban_time") or 0), "max_ban_time": int(found.get("max_ban_time") or 0), "max_attempts": int(found.get("max_attempts") or 0),
	        "retry_window": int(found.get("retry_window") or 0), "increment": bool(found.get("ban_time_increment")),
	        "active": active, "whitelist": lines(found.get("whitelist")), "blacklist": lines(found.get("blacklist")),
	        "permanent": [str(item) for item in found.get("perm_bans") or [] if isinstance(item, (str, dict)) and str(item)]}


def ban_action(settings, action, network="", values=None, opener=None):
	"""A ban lifted (unban), or the lists (whitelist, blacklist) or settings saved as given"""
	if action == "unban":
		return call(settings, "POST", "edit/fail2ban", {"items": [str(network)], "attr": {"action": "unban"}}, opener=opener)
	if action == "unban_all":
		return call(settings, "POST", "edit/fail2ban", {"items": [], "attr": {"action": "unban-all"}}, opener=opener)
	if action == "settings":
		values = values or {}
		attr = {}
		for key, low, high in (("ban_time", 60, 31_536_000), ("max_ban_time", 60, 31_536_000), ("max_attempts", 1, 100), ("retry_window", 60, 86_400)):
			if key in values:
				number = int(values[key])
				if not low <= number <= high:
					raise ValueError(f"{key.replace('_', ' ').capitalize()} must be {low} to {high}.")
				attr[key] = number
		attr["ban_time_increment"] = 1 if values.get("increment", True) else 0
		for key in ("whitelist", "blacklist"):
			if key in values:
				networks = [str(item).strip() for item in values[key] if str(item).strip()]
				for item in networks:
					if not re.fullmatch(r"[0-9a-fA-F.:]+(?:/\d{1,3})?", item) or item.endswith("/0"):
						raise ValueError(f"{item} is not an address or a network.")
				attr[key] = "\n".join(networks)
		return call(settings, "POST", "edit/fail2ban", {"items": [], "attr": attr}, opener=opener)
	raise ValueError("Not something done to a ban.")


def rate_limits(settings, opener=None):
	"""How many mails each domain and mailbox may send: {domains: {name: {value, frame}}, mailboxes: {...}}"""
	def read(found):
		limits = {}
		for name, item in (found.items() if isinstance(found, dict) else []):
			if isinstance(item, dict) and str(item.get("value") or "").isdigit() and int(item["value"]):
				limits[name] = {"value": int(item["value"]), "frame": str(item.get("frame") or "h")}
		return limits
	return {"domains": read(call(settings, "GET", "get/rl-domain/all", opener=opener)),
	        "mailboxes": read(call(settings, "GET", "get/rl-mbox/all", opener=opener))}


def set_rate_limit(settings, kind, name, value, frame, opener=None):
	"""A domain's or mailbox's limit set (value 0: no limit)"""
	if kind not in ("domain", "mailbox") or frame not in FRAMES:
		raise ValueError("Give a domain or mailbox, and a second, minute, hour or day.")
	value = int(value or 0)
	if not 0 <= value <= 1_000_000:
		raise ValueError("Give how many mails, from 0 (no limit).")
	name = str(name or "").strip().lower()
	if not (DOMAIN.fullmatch(name) if kind == "domain" else re.fullmatch(r"[^@\s]+@[^@\s]+", name)):
		raise ValueError("That is not a domain or a mailbox.")
	return call(settings, "POST", "edit/rl-domain" if kind == "domain" else "edit/rl-mbox",
	            {"items": [name], "attr": {"rl_value": value or "", "rl_frame": frame}}, opener=opener)


def spam_filter(settings, domain, opener=None):
	"""A domain's own allow and deny lists: {allow: [{id, sender}], deny: [...]}"""
	domain = domain_name(domain)

	def entries(kind):
		found = call(settings, "GET", f"get/policy_{kind}_domain/{domain}", opener=opener)
		items = found.values() if isinstance(found, dict) else found if isinstance(found, list) else []
		return [{"id": str(item.get("prefid") or ""), "sender": str(item.get("value") or "")} for item in items if isinstance(item, dict) and item.get("prefid")]
	return {"domain": domain, "allow": entries("wl"), "deny": entries("bl")}


def add_spam_rule(settings, domain, kind, sender, opener=None):
	"""A sender (or a pattern with *) a domain always takes (allow) or never takes (deny)"""
	if kind not in ("allow", "deny"):
		raise ValueError("Allow or deny.")
	sender = str(sender or "").strip().lower()
	if not re.fullmatch(r"[a-z0-9@_.*+-]{1,254}", sender) or sender.strip("*@.") == "":
		raise ValueError("Give a sender, or a pattern such as *@example.com.")
	return call(settings, "POST", "add/domain-policy", {"domain": domain_name(domain), "object_list": "wl" if kind == "allow" else "bl", "object_from": sender},
	            opener=opener)


def delete_spam_rule(settings, ids, opener=None):
	return call(settings, "POST", "delete/domain-policy", _ids(ids, re.compile(r"[0-9]{1,12}")), opener=opener)


def spam_score(settings, opener=None):
	"""The scores mail is marked as spam at, and rejected at: (low, high), mailcow's for all mailboxes"""
	found = call(settings, "GET", "get/spam-score/all", opener=opener)
	parts = str((found or {}).get("score") or "").split(",") if isinstance(found, dict) else []
	try:
		return {"low": float(parts[0]), "high": float(parts[1])}
	except (IndexError, ValueError):
		return {"low": None, "high": None}
