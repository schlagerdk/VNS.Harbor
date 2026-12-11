"""Proxmox in Harbor (phase 16 of dev/HARBOR.md): the cluster Harbor's servers run on, reached with an API token.

  /etc/harbor/secrets/proxmox.json   {host, port, token_id, secret, fingerprint, pool} (root only)

The token (user@realm!name and its secret) has a role of its own with only what Harbor does (PRIVILEGES). Harbor makes
them itself from root's login, given once and not kept (set_up): the user harbor@pve, the role Harbor over the
datacenter, and a token for each Harbor server; or one is made by hand in Proxmox and given. Proxmox's certificate is
its own (self-signed): its SHA-256 fingerprint is kept when the cluster is connected, and every call after checks it,
so a certificate that changes is refused, not trusted.

A new server is a clone of a template made with cloud-init (phase 16): its name, CPU, memory and disk, its address and
gateway, and the template's SSH keys with this Harbor's added, so Harbor logs in to it as root from its first boot.
"""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import time
import urllib.parse

SETTINGS = Path("/etc/harbor/secrets/proxmox.json")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
TOKEN_ID = re.compile(r"[A-Za-z0-9._-]+@[A-Za-z0-9._-]+![A-Za-z0-9._-]+")
SECRET = re.compile(r"[A-Za-z0-9-]{8,128}")
POOL = re.compile(r"[A-Za-z0-9._-]{0,64}")
FINGERPRINT = re.compile(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}")
NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
ADDRESS = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})/(\d{1,2})")
IP = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
BRIDGE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,15}")


class ProxmoxError(Exception):
	"""Proxmox said no, or was not reached: its message, for the admin to show"""


class TokensLeft(ProxmoxError):
	"""Harbor's user has tokens besides this server's: another Harbor server's, or one left there (made by hand). others:
	their names, to be removed with the user only when that is chosen"""

	def __init__(self, message, others):
		super().__init__(message)
		self.others = others


def load(path=SETTINGS):
	try:
		found = json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) and found.get("host") and found.get("token_id") and found.get("secret") else {}


def shown(settings):
	"""What a page may know of the cluster: never the secret"""
	if not settings:
		return {"configured": False}
	return {"configured": True, **{key: settings.get(key, "") for key in ("host", "port", "token_id", "fingerprint", "pool")}}


def validate(data, current=None):
	"""{host, port, token_id, secret, pool}; an empty secret keeps the one saved for the same token"""
	current = current or {}
	if not isinstance(data, dict):
		raise ValueError("Give the Proxmox host and its API token.")
	host = str(data.get("host") or "").strip().lower()
	port = str(data.get("port") or "8006").strip()
	token_id = str(data.get("token_id") or "").strip()
	secret = str(data.get("secret") or "").strip() or (current.get("secret", "") if current.get("token_id") == token_id else "")
	pool = str(data.get("pool") or "").strip()
	if not HOST.fullmatch(host):
		raise ValueError("Give the Proxmox host: one of its nodes' names or addresses.")
	if not port.isdigit() or not 1 <= int(port) <= 65535:
		raise ValueError("Give Proxmox's port (8006).")
	if not TOKEN_ID.fullmatch(token_id):
		raise ValueError("Give the token's ID as user@realm!name, such as harbor@pve!harbor.")
	if not SECRET.fullmatch(secret):
		raise ValueError("Paste the token's secret (shown once, when the token was made).")
	if not POOL.fullmatch(pool):
		raise ValueError("A pool's name is letters, digits and . _ -")
	return {"host": host, "port": int(port), "token_id": token_id, "secret": secret, "pool": pool}


def save(settings, path=SETTINGS):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
		json.dump(settings, stream)
	os.replace(temporary, path)


def remove(path=SETTINGS):
	Path(path).unlink(missing_ok=True)


def formatted(der):
	digest = hashlib.sha256(der).hexdigest().upper()
	return ":".join(digest[index:index + 2] for index in range(0, len(digest), 2))


def context():
	# Proxmox's own certificate is not signed by anyone the system trusts: its fingerprint is checked instead
	found = ssl.create_default_context()
	found.check_hostname = False
	found.verify_mode = ssl.CERT_NONE
	return found


def fingerprint(host, port=8006, timeout=10):
	"""The SHA-256 fingerprint of the certificate Proxmox shows, as Proxmox writes it (AA:BB:…)"""
	try:
		with socket.create_connection((host, int(port)), timeout=timeout) as raw, context().wrap_socket(raw, server_hostname=host) as wrapped:
			return formatted(wrapped.getpeercert(binary_form=True))
	except OSError as error:
		raise ProxmoxError(f"Proxmox was not reached at {host}:{port}: {error}") from None


class Connection:
	"""The HTTPS connection to Proxmox, its certificate checked against the fingerprint kept"""

	def __init__(self, settings, timeout=30):
		self.settings = settings
		self.timeout = timeout

	def request(self, method, path, body=None):
		settings = self.settings
		connection = http.client.HTTPSConnection(settings["host"], int(settings.get("port") or 8006), timeout=self.timeout, context=context())
		try:
			connection.connect()
			seen = formatted(connection.sock.getpeercert(binary_form=True))
			if seen != settings.get("fingerprint"):
				raise ProxmoxError(f"Proxmox's certificate is not the one kept ({seen}): connect it again if it was renewed.")
			headers = self.headers()
			data = None
			if body is not None:
				# A list (a guest agent's command) as the same name again for each part, as Proxmox takes an array
				data = urllib.parse.urlencode(body, doseq=True)
				headers["Content-Type"] = "application/x-www-form-urlencoded"
			connection.request(method, "/api2/json" + path, body=data, headers=headers)
			response = connection.getresponse()
			text = response.read().decode("utf-8", "replace")
			return response.status, response.reason, text
		except OSError as error:
			raise ProxmoxError(f"Proxmox was not reached: {error}") from None
		finally:
			connection.close()


	def headers(self):
		return {"Authorization": f"PVEAPIToken={self.settings['token_id']}={self.settings['secret']}", "User-Agent": "Harbor"}


class TicketConnection(Connection):
	"""Logged in as a user (root, once, to set Harbor up): its ticket as a cookie, and the CSRF token Proxmox wants on
	every change"""

	def __init__(self, settings, ticket, csrf, timeout=30):
		super().__init__(settings, timeout)
		self.ticket, self.csrf = ticket, csrf

	def headers(self):
		return {"Cookie": f"PVEAuthCookie={self.ticket}", "CSRFPreventionToken": self.csrf, "User-Agent": "Harbor"}


class LoginConnection(Connection):
	"""Before there is a ticket: the login itself"""

	def headers(self):
		return {"User-Agent": "Harbor"}


def call(settings, method, path, body=None, connection=None):
	"""One call to Proxmox's API: its data, or a ProxmoxError with what it said"""
	if not settings:
		raise ProxmoxError("No Proxmox cluster is connected (Servers, Proxmox).")
	status, reason, text = (connection or Connection(settings)).request(method, path, body)
	try:
		answer = json.loads(text or "{}")
	except ValueError:
		answer = {}
	if status != 200:
		errors = answer.get("errors") if isinstance(answer, dict) else None
		detail = "; ".join(f"{key}: {value}".strip() for key, value in errors.items()) if isinstance(errors, dict) else ""
		message = answer.get("message", "").strip() if isinstance(answer, dict) and isinstance(answer.get("message"), str) else ""
		raise ProxmoxError(detail or message or f"Proxmox answered {status} {reason}".strip())
	return answer.get("data") if isinstance(answer, dict) else None


# ---- Set up from root: Harbor's own user, role and API token made by Harbor, root's password used once and not kept
# What Harbor does in Proxmox, and nothing more: clone, configure, start and stop, move and watch VMs, reach their guest
# agent (its SSH key, its address), and read the nodes and storage
ROLE = "Harbor"
USER = "harbor@pve"
# The pool Harbor's new VMs go in, made where it is not there
POOL_NAME = "harbor"
# VM.Config.HWType: a VM's hotplug (CPUs and memory added while it runs, 1.0.249)
PRIVILEGES = ("VM.Allocate", "VM.Audit", "VM.Clone", "VM.Config.CPU", "VM.Config.Cloudinit", "VM.Config.Disk", "VM.Config.HWType", "VM.Config.Memory",
	"VM.Config.Network", "VM.Config.Options", "VM.GuestAgent.Unrestricted", "VM.Migrate", "VM.PowerMgmt", "Datastore.AllocateSpace",
	"Datastore.Audit", "Pool.Audit", "Pool.Allocate", "SDN.Use", "Sys.Audit")
LOGIN = re.compile(r"[A-Za-z0-9._-]+@[A-Za-z0-9._-]+")


def token_name(host_name=None):
	"""This Harbor's token: a token each, so one Harbor setting itself up does not undo another's"""
	name = re.sub(r"[^a-z0-9-]", "-", (host_name or socket.gethostname()).split(".")[0].lower()).strip("-") or "server"
	return f"harbor-{name}"[:60]


def set_up(data, connection=None, host_name=None):
	"""Harbor's role, user and API token made in Proxmox, logged in once as an administrator (root@pam): the settings to
	keep (the token, never root's password) and what was done. Run again, it brings the role up to date and makes the
	token anew. data: {host, port, user, password, pool}"""
	if not isinstance(data, dict):
		raise ValueError("Give the Proxmox host, and root's login.")
	host = str(data.get("host") or "").strip().lower()
	port = str(data.get("port") or "8006").strip()
	user = str(data.get("user") or "root@pam").strip()
	password = str(data.get("password") or "")
	pool = str(data.get("pool") or "").strip() or POOL_NAME
	if not HOST.fullmatch(host):
		raise ValueError("Give the Proxmox host: one of its nodes' names or addresses.")
	if not port.isdigit() or not 1 <= int(port) <= 65535:
		raise ValueError("Give Proxmox's port (8006).")
	if not LOGIN.fullmatch(user) or not password or len(password) > 512:
		raise ValueError("Give the login (root@pam) and its password.")
	if not POOL.fullmatch(pool):
		raise ValueError("A pool's name is letters, digits and . _ -")
	settings = {"host": host, "port": int(port), "fingerprint": fingerprint(host, port) if connection is None else data.get("fingerprint", "")}
	logged_in = root_login(settings, user, password, connection)
	done = []
	privileges = ",".join(PRIVILEGES)
	roles = {item.get("roleid") for item in call(settings, "GET", "/access/roles", connection=logged_in) or [] if isinstance(item, dict)}
	if ROLE in roles:
		call(settings, "PUT", f"/access/roles/{ROLE}", {"privs": privileges}, logged_in)
		done.append(f"The role {ROLE} brought up to date")
	else:
		call(settings, "POST", "/access/roles", {"roleid": ROLE, "privs": privileges}, logged_in)
		done.append(f"Made the role {ROLE}")
	users = {item.get("userid") for item in call(settings, "GET", "/access/users", connection=logged_in) or [] if isinstance(item, dict)}
	if USER not in users:
		call(settings, "POST", "/access/users", {"userid": USER, "comment": "Harbor: made by Harbor, for its API tokens", "enable": 1}, logged_in)
		done.append(f"Made the user {USER}")
	pools = {item.get("poolid") for item in call(settings, "GET", "/pools", connection=logged_in) or [] if isinstance(item, dict)}
	if pool not in pools:
		call(settings, "POST", "/pools", {"poolid": pool, "comment": "Harbor's VMs"}, logged_in)
		done.append(f"Made the pool {pool}")
	# Over the whole datacenter: Harbor finds its servers' VMs wherever they are, and the nodes they may move to
	call(settings, "PUT", "/access/acl", {"path": "/", "users": USER, "roles": ROLE, "propagate": 1}, logged_in)
	done.append(f"Gave {USER} the role {ROLE} over the datacenter")
	name = token_name(host_name)
	try:
		call(settings, "DELETE", f"/access/users/{USER}/token/{name}", connection=logged_in)
	except ProxmoxError:
		pass
	token = call(settings, "POST", f"/access/users/{USER}/token/{name}", {"privsep": 0, "comment": "Harbor on this server: made by Harbor"}, logged_in) or {}
	if not token.get("value"):
		raise ProxmoxError("Proxmox made no token secret.")
	done.append(f"Made the API token {USER}!{name}")
	return {**settings, "token_id": token.get("full-tokenid") or f"{USER}!{name}", "secret": token["value"], "pool": pool}, done


def root_login(settings, user, password, connection=None):
	"""Logged in as an administrator (root@pam) with its password, once: a connection with its ticket. A login with a
	second factor is said, not asked: a token is given instead"""
	found = call(settings, "POST", "/access/ticket", {"username": user, "password": password}, connection or LoginConnection(settings)) or {}
	if not found.get("ticket") or found.get("NeedTFA") or str(found.get("ticket", "")).startswith("PVE:!tfa!"):
		raise ProxmoxError(f"{user} logs in with a second factor: make the API token in Proxmox, and give it here instead.")
	return connection or TicketConnection(settings, found["ticket"], found.get("CSRFPreventionToken", ""))


def clean_up(settings, data, connection=None):
	"""What set_up made taken out of Proxmox again, logged in once as root, as the last Harbor server lets the cluster
	go: the user harbor@pve (with its token), the role Harbor, and the pool while no VM is in it. Refused while another
	Harbor server's token is the user's: it would stop working. [what was done]"""
	user = str((data or {}).get("user") or "root@pam").strip()
	password = str((data or {}).get("password") or "")
	if not LOGIN.fullmatch(user) or not password or len(password) > 512:
		raise ValueError("Give the login (root@pam) and its password.")
	logged_in = root_login(settings, user, password, connection)
	own = settings.get("token_id", "").partition("!")[2]
	# Gone already (another Harbor server cleaned up): what is left is still taken out, what is gone is passed by
	users = {item.get("userid") for item in call(settings, "GET", "/access/users", connection=logged_in) or [] if isinstance(item, dict)}
	present = USER in users
	tokens = [item.get("tokenid") for item in call(settings, "GET", f"/access/users/{USER}/token", connection=logged_in) or [] if isinstance(item, dict)] if present else []
	others = [name for name in tokens if name and name != own]
	# Removed with the user only as chosen (a token no Harbor server uses any more, made by hand, say)
	chosen = set((data or {}).get("also_tokens") or [])
	if others and not set(others) <= chosen:
		raise TokensLeft(f"{USER} has other tokens: {', '.join(f'{USER}!{name}' for name in others)}. If nothing uses them any more, tick "
			"Also remove them below and Remove again; else remove Proxmox on the servers using them first.", others)
	done = []
	if present:
		call(settings, "DELETE", f"/access/users/{USER}", connection=logged_in)
		done.append(f"Removed the user {USER} and its token{'s' if others else ''}")
	else:
		done.append(f"The user {USER} was gone already")
	roles = {item.get("roleid") for item in call(settings, "GET", "/access/roles", connection=logged_in) or [] if isinstance(item, dict)}
	if ROLE in roles:
		call(settings, "DELETE", f"/access/roles/{ROLE}", connection=logged_in)
		done.append(f"Removed the role {ROLE}")
	pool = settings.get("pool") or ""
	pools = {item.get("poolid") for item in call(settings, "GET", "/pools", connection=logged_in) or [] if isinstance(item, dict)}
	if pool and pool in pools:
		members = (call(settings, "GET", f"/pools/{urllib.parse.quote(pool)}", connection=logged_in) or {}).get("members") or []
		if members:
			done.append(f"Kept the pool {pool}: {len(members)} VM{'s' if len(members) != 1 else ''} or disk{'s' if len(members) != 1 else ''} in it")
		else:
			call(settings, "DELETE", f"/pools/{urllib.parse.quote(pool)}", connection=logged_in)
			done.append(f"Removed the pool {pool}")
	return done


def made_by_harbor(settings):
	"""Whether the token kept is one Harbor made for this server (set_up): then it goes from Proxmox when the cluster is
	removed here"""
	return str(settings.get("token_id") or "").startswith(f"{USER}!harbor-")


def remove_token(settings, data, connection=None):
	"""This server's token taken out of Proxmox, logged in once as root (Proxmox does not let a token take itself out):
	the user harbor@pve and the role Harbor stay, for other Harbor servers"""
	user = str((data or {}).get("user") or "root@pam").strip()
	password = str((data or {}).get("password") or "")
	if not LOGIN.fullmatch(user) or not password or len(password) > 512:
		raise ValueError("Give the login (root@pam) and its password.")
	logged_in = root_login(settings, user, password, connection)
	owner, _, name = settings["token_id"].partition("!")
	try:
		call(settings, "DELETE", f"/access/users/{owner}/token/{name}", connection=logged_in)
	except ProxmoxError as error:
		# Gone already (its user removed by another Harbor server): nothing left to take out
		if "no such" not in str(error).lower():
			raise
		return [f"The API token {settings['token_id']} was gone already"]
	return [f"Removed the API token {settings['token_id']}"]


def verify(settings, connection=None):
	"""Whether the token works: Proxmox's version"""
	found = call(settings, "GET", "/version", connection=connection) or {}
	return found.get("version", "")


def resources(settings, connection=None):
	return [item for item in call(settings, "GET", "/cluster/resources?type=vm", connection=connection) or [] if isinstance(item, dict)]


def templates(settings, connection=None):
	"""The VM templates Harbor may clone: [{vmid, name, node}]"""
	return sorted(({"vmid": int(item["vmid"]), "name": item.get("name", ""), "node": item.get("node", "")} for item in resources(settings, connection)
		if item.get("type") == "qemu" and item.get("template")), key=lambda item: item["vmid"])


def nodes(settings, connection=None):
	"""The nodes that are online, by name"""
	return sorted(item["node"] for item in call(settings, "GET", "/nodes", connection=connection) or [] if item.get("status") == "online")


def next_id(settings, connection=None):
	return int(call(settings, "GET", "/cluster/nextid", connection=connection))


def guests(settings, connection=None):
	"""Every VM, container and template the token sees: [{vmid, name, node, kind, template}], by ID"""
	return sorted(({"vmid": int(item["vmid"]), "name": item.get("name", ""), "node": item.get("node", ""), "kind": item.get("type", ""),
		"template": bool(item.get("template"))} for item in resources(settings, connection) if item.get("vmid") is not None), key=lambda item: item["vmid"])


def conflicts(settings, values, listed, connection=None):
	"""What stands in a new VM's way, by its field: {vmid|vm_name|address: why}. Its ID taken, its name in Servers or in
	Proxmox, its address another's (in Servers, or a guest's in Proxmox). listed: Servers' entries"""
	found = {}
	what = lambda guest: "a template" if guest["template"] else ("a container" if guest["kind"] == "lxc" else "a VM")
	every = guests(settings, connection)
	vmid, name, host = values.get("vmid"), values.get("name") or "", (values.get("address") or "").split("/")[0]
	taken = next((guest for guest in every if guest["vmid"] == vmid), None)
	if taken:
		found["vmid"] = f"VM ID {vmid} is taken: {taken['name'] or 'unnamed'}, {what(taken)} on {taken['node']}."
	named = next((guest for guest in every if name and guest["name"].lower() == name.lower()), None)
	if name in listed:
		found["vm_name"] = f"There is a server {name} in Servers already."
	elif named:
		found["vm_name"] = f"Proxmox has {name} already: {what(named)}, {named['vmid']} on {named['node']}."
	if host:
		server = next((key for key, entry in listed.items() if isinstance(entry, dict) and entry.get("host") == host), None)
		guest = None if server else find_guest(settings, host, connection)
		if server:
			found["address"] = f"{host} is {server}'s in Servers."
		elif guest:
			found["address"] = f"{host} is {guest['name'] or 'unnamed'}'s: {what({**guest, 'template': False})} {guest['vmid']} on {guest['node']}."
	return found


def vm_config(settings, node, vmid, connection=None):
	return call(settings, "GET", f"/nodes/{node}/qemu/{int(vmid)}/config", connection=connection) or {}


def boot_disk(config):
	"""The disk a VM boots from (boot: order=scsi0;…), else its first disk"""
	order = re.search(r"order=([^,]+)", str(config.get("boot", "")))
	for name in (order.group(1).split(";") if order else []):
		if name in config and "media=cdrom" not in str(config[name]):
			return name
	return next((name for name in sorted(config) if re.fullmatch(r"(scsi|virtio|sata|ide)\d+", name) and "media=cdrom" not in str(config[name])), "scsi0")


def disk_size(value):
	"""A disk's size in GB from its config (…,size=10G or 10240M)"""
	match = re.search(r"size=(\d+(?:\.\d+)?)([KMGT])", str(value))
	if not match:
		return 0
	return float(match.group(1)) * {"K": 1 / 2**20, "M": 1 / 1024, "G": 1, "T": 1024}[match.group(2)]


def wait(settings, node, upid, timeout=600, connection=None, sleep=time.sleep):
	"""A task of Proxmox's (a clone, a start) followed until it ends: Stop with its status when it fails"""
	quoted = urllib.parse.quote(upid, safe="")
	deadline = time.monotonic() + timeout
	while True:
		found = call(settings, "GET", f"/nodes/{node}/tasks/{quoted}/status", connection=connection) or {}
		if found.get("status") == "stopped":
			if found.get("exitstatus") != "OK":
				raise ProxmoxError(f"Proxmox's task ended with: {found.get('exitstatus') or 'an error'}")
			return
		if time.monotonic() > deadline:
			raise ProxmoxError("Proxmox's task did not end in time.")
		sleep(2)


def ssh_keys(config, extra):
	"""The template's SSH keys (kept URL-encoded in its config), with extra added once"""
	keys = urllib.parse.unquote(str(config.get("sshkeys") or "")).splitlines()
	for key in extra:
		if key and key not in keys:
			keys.append(key)
	return "\n".join(line for line in keys if line.strip()) + "\n"


def network(net0, bridge, vlan):
	"""A network card's config on another bridge and VLAN (none: 0), its model, MAC address and the rest kept"""
	parts = [part for part in str(net0).split(",") if part and not part.startswith(("bridge=", "tag="))]
	return ",".join([*parts[:1], f"bridge={bridge}", *([f"tag={vlan}"] if vlan else []), *parts[1:]])


def bridges(settings, connection=None):
	"""The bridges of the nodes online, by name (vmbr0, vmbr1, …)"""
	found = set()
	for node in nodes(settings, connection):
		for item in call(settings, "GET", f"/nodes/{node}/network?type=any_bridge", connection=connection) or []:
			if item.get("iface"):
				found.add(item["iface"])
	return sorted(found)


# ---- A template made by Harbor where Proxmox has none: Ubuntu's newest cloud image fetched by Proxmox itself to a node,
# a VM made from it with a cloud-init drive and the guest agent, made a template, and the image deleted after. Root's
# login once: fetching a file to a node is Sys.Modify, which Harbor's own role has not
UBUNTU = "https://cloud-images.ubuntu.com/releases/"
VERSION = re.compile(r"\d{2}\.\d{2}")


def storages(settings, node, connection=None):
	"""A node's storage that is on: [{storage, content: [...], type, avail}]"""
	if not NODE.fullmatch(node or ""):
		raise ValueError("Choose the node.")
	return sorted(({"storage": item["storage"], "content": [part for part in str(item.get("content") or "").split(",") if part], "type": item.get("type", ""),
		"avail": int(item.get("avail") or 0)} for item in call(settings, "GET", f"/nodes/{node}/storage?enabled=1", connection=connection) or []
		if isinstance(item, dict) and item.get("storage") and item.get("active", 1)), key=lambda item: item["storage"])


def newest_ubuntu(fetch=None):
	"""Ubuntu's newest release with a cloud image: {version, url, sha256, file}, read from cloud-images.ubuntu.com (its
	releases, newest first, the first with the image in its SHA256SUMS)"""
	import urllib.request

	def read(url):
		if fetch:
			return fetch(url)
		with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Harbor"}), timeout=30) as response:
			return response.read().decode("utf-8", "replace")
	try:
		versions = sorted(set(re.findall(r'href="(\d{2}\.\d{2})/"', read(UBUNTU))), key=lambda item: tuple(int(part) for part in item.split(".")), reverse=True)
		for version in versions:
			image = f"ubuntu-{version}-server-cloudimg-amd64.img"
			try:
				sums = read(f"{UBUNTU}{version}/release/SHA256SUMS")
			except OSError:
				continue
			found = re.search(rf"^([0-9a-f]{{64}}) [ *]{re.escape(image)}$", sums, re.M)
			if found:
				return {"version": version, "url": f"{UBUNTU}{version}/release/{image}", "sha256": found[1], "file": image}
	except OSError as error:
		raise ProxmoxError(f"Ubuntu's cloud images were not reached: {error}") from None
	raise ProxmoxError("Ubuntu's cloud images list no release with a server image.")


def template_name(version):
	return f"ubuntu-{version.replace('.', '')}-template"


def make_template(system, settings, values, login, password, connection=None, fetch=None, sleep=None):
	"""harbor servers proxmox-template: the newest Ubuntu made a template on a node, as template 9000 was made by hand: a
	VM made from the cloud image, started once at a passing address with Harbor's key, made ready (the time zone and
	keyboard of the others, no network in its initrd, up to date with the guest agent), cleared of what each clone makes
	anew, shut down and made a template; the image deleted once its disk is made. values: {node, storage (where the
	image is fetched to), disk_storage, vmid, bridge, disk (GB), address (with its prefix), gateway}"""
	from harbor.core.system import Stop
	from harbor.server import servers
	sleep = sleep or system.sleep
	node, storage, disk_storage, bridge = values["node"], values["storage"], values["disk_storage"], values["bridge"]
	vmid, disk = int(values["vmid"]), int(values.get("disk") or 8)
	address, gateway = str(values.get("address") or ""), str(values.get("gateway") or "")
	if not all(NODE.fullmatch(str(item) or "") for item in (node, storage, disk_storage)) or not BRIDGE.fullmatch(bridge or "") or not 100 <= vmid <= 999999999:
		raise Stop("Choose the node, its storage, the VM ID and the bridge.")
	if "/" not in address:
		address += "/24"
	if not ADDRESS.fullmatch(address) or not IP.fullmatch(gateway):
		raise Stop("Give an address it may have while it is made ready, and its gateway.")
	host = address.split("/")[0]
	find, allow, fetch_step = "Find Ubuntu's newest cloud image", f"Let {storage} hold disk images to import", f"Fetch the image to {storage} on {node}"
	make, clean, start = f"Make the VM {vmid} from it", "Delete the image", f"Start {vmid} once at {host}"
	ready, clear, turn = f"Make {vmid} ready: its time, keyboard, updates and guest agent", f"Clear what each clone makes anew, and shut {vmid} down", f"Make {vmid} a template"
	system.plan([find, allow, fetch_step, make, clean, start, ready, clear, turn])
	system.step(find)
	image = newest_ubuntu(fetch)
	name = template_name(image["version"])
	system.say(f"Ubuntu {image['version']}: {image['url']}")
	# Kept as Proxmox takes a disk image to import (qcow2, as Ubuntu's .img is)
	file = f"ubuntu-{image['version']}-server-cloudimg-amd64.qcow2"
	volume = f"{storage}:import/{file}"
	entry = {"host": host, "user": "root", "port": 22}
	try:
		logged_in = root_login(settings, login, password, connection)
		config = call(settings, "GET", f"/storage/{storage}", connection=logged_in) or {}
		content = [part for part in str(config.get("content") or "").split(",") if part]
		if "import" in content:
			system.skip(allow)
		else:
			system.step(allow)
			call(settings, "PUT", f"/storage/{storage}", {"content": ",".join([*content, "import"])}, logged_in)
		system.step(fetch_step)
		fetched = False
		try:
			upid = call(settings, "POST", f"/nodes/{node}/storage/{storage}/download-url", {"url": image["url"], "content": "import", "filename": file,
				"checksum": image["sha256"], "checksum-algorithm": "sha256", "verify-certificates": 1}, logged_in)
			fetched = True
			wait(settings, node, upid, timeout=3600, connection=logged_in, sleep=sleep)
			system.step(make)
			# As template 9000 is: its standard display (the console shows it), its card on the bridge with no VLAN (New VM
			# sets one), the guest agent, root logging in with the keys cloud-init is given
			body = {"vmid": vmid, "name": name, "memory": 2048, "cores": 2, "ostype": "l26", "scsihw": "virtio-scsi-single",
				"scsi0": f"{disk_storage}:0,import-from={volume},discard=on", "ide2": f"{disk_storage}:cloudinit", "boot": "order=scsi0",
				"agent": "enabled=1", "net0": f"virtio,bridge={bridge}", "ciuser": "root", "ipconfig0": f"ip={address},gw={gateway}",
				"sshkeys": urllib.parse.quote(servers.key(system) + "\n", safe=""), "ciupgrade": 0,
				# CPUs and memory added to its clones while they run (Health's Take in use); turned off on the template, its
				# clones have it off too
				"hotplug": HOTPLUG, "numa": 1}
			if settings.get("pool"):
				body["pool"] = settings["pool"]
			# Root's password on the console, where one is given: kept by Proxmox (hashed) in its cloud-init, so each
			# clone has it too
			if values.get("cipassword"):
				body["cipassword"] = values["cipassword"]
			upid = call(settings, "POST", f"/nodes/{node}/qemu", body, logged_in)
			wait(settings, node, upid, timeout=1800, connection=logged_in, sleep=sleep)
			try:
				call(settings, "PUT", f"/nodes/{node}/qemu/{vmid}/resize", {"disk": "scsi0", "size": f"{disk}G"}, logged_in)
			except ProxmoxError as error:
				system.say(f"Its disk kept as the image has it: {error}")
		finally:
			# The image is not kept, done or not: its disk is made from it, and that is all it is for
			if fetched:
				system.step(clean)
				try:
					upid = call(settings, "DELETE", f"/nodes/{node}/storage/{storage}/content/{urllib.parse.quote(volume, safe='')}", connection=logged_in)
					if isinstance(upid, str) and upid.startswith("UPID:"):
						wait(settings, node, upid, timeout=300, connection=logged_in, sleep=sleep)
				except ProxmoxError as error:
					system.say(f"The image was not deleted: {error}. Delete {volume} in Proxmox.")
		system.step(start)
		servers.forget_host_key(system, host, 22)
		upid = call(settings, "POST", f"/nodes/{node}/qemu/{vmid}/status/start", {}, logged_in)
		wait(settings, node, upid, connection=logged_in, sleep=sleep)

		def answers(tries):
			for _ in range(tries):
				if servers.remote(system, entry, "test -f /var/lib/cloud/instance/boot-finished", check=False).ok:
					return True
				sleep(5)
			return False
		# The cloud image's own first boot takes its card with DHCP before cloud-init gives it the address: restarted once,
		# as New VM does (the template made here has no network in its initrd, so its clones do not)
		if not answers(12):
			system.detail("Not at its address after its first boot: restarted once, as Ubuntu's cloud image needs")
			upid = call(settings, "POST", f"/nodes/{node}/qemu/{vmid}/status/reboot", {"timeout": 60}, logged_in)
			wait(settings, node, upid, timeout=180, connection=logged_in, sleep=sleep)
			if not answers(48):
				raise Stop(f"VM {vmid} did not answer at {host}: look at its console in Proxmox (its address, gateway and bridge). It is left as it is, not a template.")
		system.step(ready)
		zone = time_zone(system)
		if zone:
			servers.remote(system, entry, f"timedatectl set-timezone {zone}", check=False)
		layout = keyboard(settings, logged_in)
		if layout:
			servers.remote(system, entry, keyboard_command(*layout), check=False)
		if not servers.remote(system, entry, NO_INITRD_NETWORK, check=False).ok:
			system.warn("The network was not taken out of its initrd: each clone will need a restart at its first boot.")
		if not servers.remote(system, entry, UPDATE, check=False).ok:
			system.warn("It was not updated fully, or its guest agent is not running: New VM does it on each clone.")
		system.step(clear)
		# Each clone a machine of its own: cloud-init runs again, a new machine-id and SSH host keys, no address of its own
		# and no key in it; then shut down from inside, as it is
		servers.remote(system, entry, CLEAR_FOR_TEMPLATE, check=False)
		for _ in range(60):
			status = call(settings, "GET", f"/nodes/{node}/qemu/{vmid}/status/current", connection=logged_in) or {}
			if status.get("status") == "stopped":
				break
			sleep(2)
		else:
			upid = call(settings, "POST", f"/nodes/{node}/qemu/{vmid}/status/stop", {}, logged_in)
			wait(settings, node, upid, timeout=120, connection=logged_in, sleep=sleep)
		# Its passing address and Harbor's key taken out: New VM gives each clone its own
		call(settings, "PUT", f"/nodes/{node}/qemu/{vmid}/config", {"delete": "ipconfig0,sshkeys"}, logged_in)
		system.step(turn)
		upid = call(settings, "POST", f"/nodes/{node}/qemu/{vmid}/template", {}, logged_in)
		if isinstance(upid, str) and upid.startswith("UPID:"):
			wait(settings, node, upid, timeout=600, connection=logged_in, sleep=sleep)
		# Proxmox's list of the cluster's VMs (what New VM reads) says so a few seconds after: waited for, so New VM finds
		# it as this ends
		for _ in range(30):
			listed = call(settings, "GET", "/cluster/resources?type=vm", connection=logged_in) or []
			if any(isinstance(item, dict) and int(item.get("vmid") or 0) == vmid and item.get("template") for item in listed):
				break
			sleep(2)
	except ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	system.say(f"{name} ({vmid}) on {node} is a template: New VM clones it.")


# A VM made ready to be a template cleared of what each clone makes anew (as template 9000 was): cloud-init's state and
# its network file, the machine-id, the SSH host keys and root's keys; then shut down
CLEAR_FOR_TEMPLATE = ("cloud-init clean --logs --machine-id --seed >/dev/null 2>&1; rm -f /etc/netplan/50-cloud-init.yaml /etc/ssh/ssh_host_* "
	"/root/.ssh/authorized_keys; truncate -s 0 /etc/machine-id; rm -f /var/lib/dbus/machine-id; sync; "
	"(sleep 2; systemctl poweroff) >/dev/null 2>&1 &")


def bridge_networks(settings, connection=None):
	"""The network each bridge is on, as a node has it set (its own address): {bridge: {cidr, gateway}}, the first node
	that gives one an address. One without an address (a bridge for VMs alone) is not there"""
	found = {}
	for node in nodes(settings, connection):
		for item in call(settings, "GET", f"/nodes/{node}/network?type=any_bridge", connection=connection) or []:
			cidr = str(item.get("cidr") or "")
			if item.get("iface") and item["iface"] not in found and ADDRESS.fullmatch(cidr):
				found[item["iface"]] = {"cidr": cidr, "gateway": str(item.get("gateway") or "")}
	return found


def checked(data):
	"""A new VM's values, as the admin sends them"""
	template, vmid = int(data.get("template") or 0), int(data.get("vmid") or 0)
	node, name = str(data.get("node") or ""), str(data.get("name") or "")
	cores, memory, disk = int(data.get("cores") or 0), int(data.get("memory") or 0), int(data.get("disk") or 0)
	sockets = int(data.get("sockets") or 1)
	address, gateway = str(data.get("address") or "").strip(), str(data.get("gateway") or "").strip()
	# An address alone is a /24, as most are: its prefix need not be typed
	if address and "/" not in address:
		address += "/24"
	bridge, vlan = str(data.get("bridge") or "").strip(), int(data.get("vlan") or 0)
	if template < 100 or not 100 <= vmid <= 999999999:
		raise ValueError("Choose the template and the new VM's ID (100 or more).")
	if not NODE.fullmatch(node):
		raise ValueError("Choose the node it runs on.")
	if not NAME.fullmatch(name):
		raise ValueError("Give it a name of lower case letters, digits and -, such as web-03.")
	if not 1 <= sockets <= 8 or not 1 <= cores <= 128 or not 1 <= memory <= 1024 or not 8 <= disk <= 16384:
		raise ValueError("Give it 1 to 8 sockets, 1 to 128 cores, 1 to 1024 GB memory and a disk of 8 GB or more.")
	if not BRIDGE.fullmatch(bridge) or not 0 <= vlan <= 4094:
		raise ValueError("Choose its network: a bridge, and a VLAN of 1 to 4094 (or none).")
	match = ADDRESS.fullmatch(address)
	if not match or not 8 <= int(match.group(2)) <= 32 or not IP.fullmatch(gateway):
		raise ValueError("Give its address (such as 10.0.0.15, or 10.0.0.15/16 for another prefix than /24) and its gateway.")
	return {"template": template, "vmid": vmid, "node": node, "name": name, "sockets": sockets, "cores": cores, "memory": memory, "disk": disk,
		"address": address, "gateway": gateway, "bridge": bridge, "vlan": vlan}


def create(settings, values, keys, step=lambda text: None, connection=None, sleep=time.sleep):
	"""A new VM cloned from a template, given its name, size, address and keys, and started. step(text) is told each part.
	Its hotplug is the template's: one that adds CPUs while it runs gives it room for more than those chosen"""
	template = next((item for item in templates(settings, connection) if item["vmid"] == values["template"]), None)
	if not template:
		raise ProxmoxError(f"There is no template {values['template']}.")
	source = vm_config(settings, template["node"], template["vmid"], connection)
	# Its template adds memory while it runs: only a size Proxmox can start it with, said before anything is made
	if "memory" in hotplugged(source) and hotplug_memory_problem(values["memory"] * 1024):
		raise ProxmoxError(hotplug_memory_problem(values["memory"] * 1024))
	if not any(str(value).endswith(":cloudinit") or "cloudinit" in str(value) for key, value in source.items() if re.fullmatch(r"(ide|scsi|sata)\d+", key)):
		raise ProxmoxError(f"{template['name']} has no cloud-init drive: its clones could not be given an address or keys.")
	step(f"Clone {template['name']} as {values['name']}")
	body = {"newid": values["vmid"], "name": values["name"], "full": 1, "target": values["node"]}
	if settings.get("pool"):
		body["pool"] = settings["pool"]
	upid = call(settings, "POST", f"/nodes/{template['node']}/qemu/{template['vmid']}/clone", body, connection)
	wait(settings, template["node"], upid, connection=connection, sleep=sleep)
	node, vmid = values["node"], values["vmid"]
	step(f"Give {values['name']} its address, size and keys")
	# Its network card as the clone has it (its model and its own MAC address), on the bridge and VLAN chosen
	clone = vm_config(settings, node, vmid, connection)
	# CPUs added while it runs, where its template has hotplug of them: room for twice those chosen (suggested_room), those
	# chosen in use
	cpus = {"cores": values["cores"]}
	if "cpu" in hotplugged(source):
		in_use = values["sockets"] * values["cores"]
		topology = node_topology(settings, node, connection)
		cpus = cpu_room(in_use, suggested_room(in_use, topology["cpus"]), topology)
	call(settings, "PUT", f"/nodes/{node}/qemu/{vmid}/config", {
		"sockets": values["sockets"], **cpus, "memory": values["memory"] * 1024,
		"net0": network(clone.get("net0") or source.get("net0") or "virtio", values["bridge"], values["vlan"]),
		"ipconfig0": f"ip={values['address']},gw={values['gateway']}",
		# The API takes the keys URL-encoded, as they are kept
		"sshkeys": urllib.parse.quote(ssh_keys(source, keys), safe=""),
		"ciupgrade": 0, "onboot": 1}, connection)
	disk = boot_disk(source)
	if values["disk"] > disk_size(source.get(disk)):
		call(settings, "PUT", f"/nodes/{node}/qemu/{vmid}/resize", {"disk": disk, "size": f"{values['disk']}G"}, connection)
	# Its cloud-init drive made again from what was just set: the clone's is the template's, with no address in it
	call(settings, "PUT", f"/nodes/{node}/qemu/{vmid}/cloudinit", {}, connection)
	step(f"Start {values['name']}")
	upid = call(settings, "POST", f"/nodes/{node}/qemu/{vmid}/status/start", {}, connection)
	wait(settings, node, upid, connection=connection, sleep=sleep)


def new_server(system, values, connection=None):
	"""harbor servers new-vm NAME: a VM cloned from a template, started, waited for until Harbor's key logs in, and added
	to Servers as an empty server, to be set up from its card (New, or another server moved there)"""
	from harbor.core.system import Stop
	from harbor.server import servers
	settings = load(system.path(str(SETTINGS)))
	if not settings:
		raise Stop("No Proxmox cluster is connected (Servers, Proxmox).")
	# Its ID, name and address free, before anything is made
	try:
		found = conflicts(settings, values, servers.servers(system), connection)
	except ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	if found:
		raise Stop(" ".join(found.values()))
	host = values["address"].split("/")[0]
	# The steps as create() tells them, named in the plan before they are taken
	planned = ["Clone the template", f"Give {values['name']} its address, size and keys", f"Start {values['name']}"]
	system.plan([*planned, f"Wait for {values['name']} to answer", f"Update {values['name']}"])
	steps = iter(planned)

	def step(text):
		system.step(next(steps))
	try:
		create(settings, values, [servers.key(system)], step=step, connection=connection, sleep=system.sleep)
	except ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	system.step(f"Wait for {values['name']} to answer")
	# Its first boot: cloud-init gives it its address and keys; a new machine at the address has a new host key
	servers.forget_host_key(system, host, 22)
	entry = {"host": host, "user": "root", "port": 22}

	def answers(tries):
		for _ in range(tries):
			if servers.remote(system, entry, "test -f /var/lib/cloud/instance/boot-finished", check=False).ok:
				return True
			system.sleep(5)
		return False
	# Ubuntu 26.04's cloud image brings its network card up with DHCP before cloud-init can name it and give it its
	# address (the rename is "busy"), at its first boot only: restarted once, it comes up at its own address. It boots in
	# half a minute: a minute without an answer is that (a template whose initrd has no network answers at once)
	if not answers(8):
		system.detail("Not at its address after its first boot: restarted once, as Ubuntu's cloud image needs")
		try:
			upid = call(settings, "POST", f"/nodes/{values['node']}/qemu/{values['vmid']}/status/reboot", {"timeout": 60}, connection)
			wait(settings, values["node"], upid, timeout=180, connection=connection, sleep=system.sleep)
		except ProxmoxError as error:
			raise Stop(f"Proxmox: {error}") from None
		if not answers(48):
			raise Stop(f"{values['name']} did not answer at {host}, not after a restart either: look at its console in Proxmox (its network, VLAN and keys).")
	# Its host keys kept from now on, also when its Cloud-Init settings are changed later
	from harbor.server.server_move import KEEP_HOST_KEYS
	servers.remote(system, entry, KEEP_HOST_KEYS, check=False)
	# This server's time zone (a cloud image is in UTC): its jobs run at the hours the others' do
	zone = time_zone(system)
	if zone:
		servers.remote(system, entry, f"timedatectl set-timezone {zone}", check=False)
	# The keyboard Proxmox is set to (Datacenter, Options), for its console: the cloud image's is US
	layout = keyboard(settings, connection)
	if layout:
		servers.remote(system, entry, keyboard_command(*layout), check=False)
	# No network in its initrd from its next boot: it takes its address from cloud-init at once, also when Switch over gives
	# it another
	if not servers.remote(system, entry, NO_INITRD_NETWORK, check=False).ok:
		system.warn(f"The network was not taken out of {values['name']}'s initrd: a new address in Proxmox needs a second restart there.")
	# Up to date from the start, whatever the template's age, with the guest agent (Proxmox then sees its address and disks,
	# and shuts it down cleanly) where the template has it not: it is in universe, whose package lists the cloud image has
	# not until they are read. Restarted where the update asks for it (a new kernel)
	system.step(f"Update {values['name']}")
	update = servers.remote(system, entry, UPDATE, check=False)
	if not update.ok:
		system.warn(f"{values['name']} was not updated fully, or its QEMU guest agent is not running: look at it there (apt full-upgrade, apt install qemu-guest-agent).")
	if "restart" in (update.stdout or ""):
		system.detail("Restarted, as its update asks")
		try:
			upid = call(settings, "POST", f"/nodes/{values['node']}/qemu/{values['vmid']}/status/reboot", {"timeout": 60}, connection)
			wait(settings, values["node"], upid, timeout=180, connection=connection, sleep=system.sleep)
		except ProxmoxError as error:
			raise Stop(f"Proxmox: {error}") from None
		system.sleep(10)
		if not answers(48):
			raise Stop(f"{values['name']} did not answer at {host} after its restart: look at its console in Proxmox.")
	servers.add(system, values["name"], host)
	system.say(f"{values['name']} runs at {host} (VM {values['vmid']} on {values['node']}). It is empty: set it up from its card, "
		"as a new Harbor or with another server moved there.")


# A new VM brought up to date, with the guest agent where its template has it not; "restart" said where the update asks
# for one. Its status is the update's, not whether a restart is asked for
UPDATE = ("export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a; apt-get update -q >/dev/null && "
	"apt-get -y -q -o Dpkg::Options::=--force-confold full-upgrade >/dev/null && "
	"{ dpkg -s qemu-guest-agent >/dev/null 2>&1 || apt-get install -y -q qemu-guest-agent >/dev/null; } && "
	"systemctl start qemu-guest-agent && apt-get -y -q autoremove --purge >/dev/null; status=$?; "
	"if [ -f /var/run/reboot-required ]; then echo restart; fi; exit $status")


# Ubuntu 26.04's initrd (dracut) takes the network card with DHCP at each boot: cloud-init cannot then name it and give it
# its address ("busy"), not until another restart. Its root is on its own disk: the initrd needs no network
NO_INITRD_NETWORK = (
	"if command -v dracut >/dev/null && ! [ -f /etc/dracut.conf.d/90-harbor-no-network.conf ]; then "
	"printf '%s\\n' '# Harbor: no network in the initrd, so that cloud-init gives the network card its address at once' "
	"'omit_dracutmodules+=\" network systemd-networkd net-lib dyn-netconf iscsi qemu-net kernel-network-modules \"' "
	"> /etc/dracut.conf.d/90-harbor-no-network.conf && dracut -f --regenerate-all >/dev/null 2>&1; fi")


# Proxmox's keyboards (Datacenter, Options, Keyboard Layout) as the console's layout and variant
KEYBOARDS = {"da": ("dk", ""), "de": ("de", ""), "de-ch": ("ch", ""), "en-gb": ("gb", ""), "en-us": ("us", ""), "es": ("es", ""),
	"fi": ("fi", ""), "fr": ("fr", ""), "fr-be": ("be", ""), "fr-ca": ("ca", "fr"), "fr-ch": ("ch", "fr"), "hu": ("hu", ""),
	"is": ("is", ""), "it": ("it", ""), "ja": ("jp", ""), "lt": ("lt", ""), "mk": ("mk", ""), "nl": ("nl", ""), "no": ("no", ""),
	"pl": ("pl", ""), "pt": ("pt", ""), "pt-br": ("br", ""), "sl": ("si", ""), "sv": ("se", ""), "tr": ("tr", "")}


def keyboard(settings, connection=None):
	"""(layout, variant) of the keyboard the cluster is set to, or None where it is not set (or cannot be read)"""
	try:
		options = call(settings, "GET", "/cluster/options", connection=connection) or {}
	except ProxmoxError:
		return None
	return KEYBOARDS.get(options.get("keyboard")) if isinstance(options, dict) else None


def keyboard_command(layout, variant=""):
	"""The console's keyboard set on a server: /etc/default/keyboard (which Ubuntu's console reads), used at once"""
	return (f"sed -i -e 's/^XKBLAYOUT=.*/XKBLAYOUT=\"{layout}\"/' -e 's/^XKBVARIANT=.*/XKBVARIANT=\"{variant}\"/' /etc/default/keyboard "
		"&& { setupcon -k --force </dev/null >/dev/null 2>&1 || true; }")


def time_zone(system):
	"""This server's time zone (Europe/Copenhagen) from where /etc/localtime points, or "" """
	try:
		target = os.readlink(system.path("/etc/localtime"))
	except OSError:
		return ""
	zone = target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else ""
	return zone if re.fullmatch(r"[A-Za-z0-9_+\-]+(?:/[A-Za-z0-9_+\-]+)*", zone) else ""


def guest_address(kind, config):
	"""A guest's address as Proxmox gives it ((address/prefix, gateway)): a VM's cloud-init ipconfig0, a container's net0"""
	text = str(config.get("ipconfig0" if kind == "qemu" else "net0") or "")
	address = re.search(r"(?:^|,)ip=(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})", text)
	gateway = re.search(r"(?:^|,)gw=(\d{1,3}(?:\.\d{1,3}){3})", text)
	return (address.group(1) if address else "", gateway.group(1) if gateway else "")


def addresses_of(host):
	"""The IPv4 addresses a server in Servers is reached at: its host may be a name (kikayo), Proxmox has the address"""
	try:
		return {host} | {found[4][0] for found in socket.getaddrinfo(host, None, socket.AF_INET)}
	except (OSError, UnicodeError):
		return {host}


def address_neighbours(settings, address, prefix=24, connection=None):
	"""What Proxmox's guests say of an address's network: the guest that has the address ({kind, vmid, name, node} or
	None), and the VLAN, bridge and gateway most of the others in its network have ("" where none says)"""
	import ipaddress
	from collections import Counter
	network = ipaddress.ip_network(f"{address}/{prefix}", strict=False)
	holder, vlans, bridges, gateways = None, Counter(), Counter(), Counter()
	for item in resources(settings, connection):
		kind = item.get("type")
		if kind not in ("qemu", "lxc") or item.get("template"):
			continue
		config = call(settings, "GET", f"/nodes/{item['node']}/{kind}/{int(item['vmid'])}/config", connection=connection) or {}
		found, gateway = guest_address(kind, config)
		if not found or ipaddress.ip_address(found.split("/")[0]) not in network:
			continue
		if found.split("/")[0] == address:
			holder = {"kind": kind, "vmid": int(item["vmid"]), "name": item.get("name", ""), "node": item["node"]}
		net0 = str(config.get("net0") or "")
		tag = re.search(r"(?:^|,)tag=(\d+)", net0)
		bridge = re.search(r"(?:^|,)bridge=([\w.-]+)", net0)
		vlans[tag.group(1) if tag else ""] += 1
		if bridge:
			bridges[bridge.group(1)] += 1
		if gateway:
			gateways[gateway] += 1
	common = lambda counter: counter.most_common(1)[0][0] if counter else ""
	return {"holder": holder, "vlan": common(vlans), "bridge": common(bridges), "gateway": common(gateways)}


def find_guest(settings, host, connection=None):
	"""The VM or container Proxmox gives the address host (or the address the name host has): {kind, node, vmid,
	name, address, gateway}, or None"""
	wanted = addresses_of(host)
	for item in resources(settings, connection):
		kind = item.get("type")
		if kind not in ("qemu", "lxc") or item.get("template"):
			continue
		config = call(settings, "GET", f"/nodes/{item['node']}/{kind}/{int(item['vmid'])}/config", connection=connection) or {}
		address, gateway = guest_address(kind, config)
		if address.split("/")[0] in wanted:
			return {"kind": kind, "node": item["node"], "vmid": int(item["vmid"]), "name": item.get("name", ""), "address": address, "gateway": gateway,
				"status": item.get("status", "")}
	return None


def put_key(settings, host, public, user="root", connection=None, sleep=time.sleep):
	"""Harbor's key added to the user's authorized_keys on a running VM, through its QEMU guest agent: for a server that
	takes no password over SSH (a VM from a cloud-init template). Added, never written over: the keys there stay. True
	when it is there; False when the address is no running VM Proxmox has, or its agent does not do it"""
	if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user or "") or not re.fullmatch(r"ssh-[a-z0-9-]+ [A-Za-z0-9+/=]+(?: [^'\n]*)?", public or ""):
		return False
	guest = find_guest(settings, host, connection)
	if not guest or guest["kind"] != "qemu" or guest.get("status") != "running":
		return False
	script = (f"h=$(getent passwd {user} | cut -d: -f6) && [ -n \"$h\" ] && g=$(id -gn {user}) && install -d -m 700 -o {user} -g \"$g\" \"$h/.ssh\" && "
	          f"f=\"$h/.ssh/authorized_keys\" && touch \"$f\" && chown {user}:\"$g\" \"$f\" && chmod 600 \"$f\" && "
	          f"(grep -qxF '{public}' \"$f\" || echo '{public}' >> \"$f\")")
	base = f"/nodes/{guest['node']}/qemu/{guest['vmid']}/agent"
	try:
		started = call(settings, "POST", f"{base}/exec", {"command": ["sh", "-c", script]}, connection) or {}
		pid = int(started.get("pid"))
		for _ in range(30):
			status = call(settings, "GET", f"{base}/exec-status?pid={pid}", connection=connection) or {}
			if status.get("exited"):
				return int(status.get("exitcode", 1)) == 0
			sleep(1)
	except (ProxmoxError, TypeError, ValueError):
		return False
	return False


def shut_down(settings, guest, connection=None, sleep=time.sleep):
	"""A guest shut down (stopped after two minutes if it does not), and not started again when its node boots"""
	path = f"/nodes/{guest['node']}/{guest['kind']}/{guest['vmid']}"
	call(settings, "PUT", f"{path}/config", {"onboot": 0}, connection)
	if guest.get("status") == "running":
		upid = call(settings, "POST", f"{path}/status/shutdown", {"timeout": 120, "forceStop": 1}, connection)
		wait(settings, guest["node"], upid, timeout=300, connection=connection, sleep=sleep)


def take_over(settings, guest, name, address, gateway, connection=None, sleep=time.sleep):
	"""A VM given another's address and name, its cloud-init drive made again, and restarted to take them"""
	path = f"/nodes/{guest['node']}/qemu/{guest['vmid']}"
	call(settings, "PUT", f"{path}/config", {"name": name, "ipconfig0": f"ip={address},gw={gateway}", "onboot": 1}, connection)
	call(settings, "PUT", f"{path}/cloudinit", {}, connection)
	upid = call(settings, "POST", f"{path}/status/reboot", {"timeout": 120}, connection)
	wait(settings, guest["node"], upid, timeout=300, connection=connection, sleep=sleep)


def health(settings, guest, connection=None):
	"""A guest's state now and over the last hour, with its node's: {guest, now, node, history: {cpu, memory}}"""
	path = f"/nodes/{guest['node']}/{guest['kind']}/{guest['vmid']}"
	now = call(settings, "GET", f"{path}/status/current", connection=connection) or {}
	node = call(settings, "GET", f"/nodes/{guest['node']}/status", connection=connection) or {}
	points = call(settings, "GET", f"{path}/rrddata?timeframe=hour&cf=AVERAGE", connection=connection) or []
	history = {"cpu": [], "memory": [], "disk": [], "node": []}
	for point in points:
		if isinstance(point, dict) and point.get("cpu") is not None and point.get("maxmem"):
			history["cpu"].append(round(float(point["cpu"]) * 100, 1))
			history["memory"].append(round(float(point.get("mem") or 0) / float(point["maxmem"]) * 100, 1))
			# A container's disk is measured by Proxmox; a VM's is inside it
			if point.get("maxdisk") and guest["kind"] == "lxc":
				history["disk"].append(round(float(point.get("disk") or 0) / float(point["maxdisk"]) * 100, 1))
	for point in call(settings, "GET", f"/nodes/{guest['node']}/rrddata?timeframe=hour&cf=AVERAGE", connection=connection) or []:
		if isinstance(point, dict) and point.get("cpu") is not None:
			history["node"].append(round(float(point["cpu"]) * 100, 1))
	memory = node.get("memory") or {}
	return {"guest": guest,
		"now": {"status": now.get("status", ""), "uptime": int(now.get("uptime") or 0), "cpu": round(float(now.get("cpu") or 0) * 100, 1),
			"cpus": int(now.get("cpus") or 0), "mem": int(now.get("mem") or 0), "maxmem": int(now.get("maxmem") or 0),
			"disk": int(now.get("disk") or 0), "maxdisk": int(now.get("maxdisk") or 0), "ha": (now.get("ha") or {}).get("managed", 0)},
		"node": {"name": guest["node"], "cpu": round(float(node.get("cpu") or 0) * 100, 1), "mem": int(memory.get("used") or 0),
			"maxmem": int(memory.get("total") or 0), "loadavg": node.get("loadavg") or []},
		"history": history}


# CPUs and memory added to a VM while it runs: hotplug of both, which needs NUMA. Network, disk and usb are Proxmox's own
# default, kept
HOTPLUG = "network,disk,usb,cpu,memory"
DEFAULT_HOTPLUG = "network,disk,usb"
# What a change to waits for the VM's restart unless hotplug takes it
HARDWARE_KEYS = ("sockets", "cores", "vcpus", "memory", "numa", "hotplug")


def hotplugged(config):
	"""What can be added to the VM while it runs: {"cpu", "memory", ...} (none of them without NUMA)"""
	value = str(config.get("hotplug", DEFAULT_HOTPLUG))
	found = set() if value == "0" else set(DEFAULT_HOTPLUG.split(",")) if value == "1" else {item.strip() for item in value.split(",") if item.strip()}
	return found if str(config.get("numa") or 0) == "1" else found - {"cpu", "memory"}


def hardware(settings, guest, connection=None):
	"""A VM's CPUs and memory as Proxmox has them, whether more can be added while it runs, and what waits for its
	restart: {kind, vmid, node, name, cpu_hotplug, memory_hotplug, vcpus, max_cpus, memory_mb, waiting: {key: {now, then}}}.
	A container takes all of it while it runs: {kind: "lxc"}"""
	if guest["kind"] != "qemu":
		config = call(settings, "GET", f"/nodes/{guest['node']}/lxc/{guest['vmid']}/config", connection=connection) or {}
		return {"kind": guest["kind"], "vmid": guest["vmid"], "node": guest["node"], "name": guest.get("name", ""),
			# cores: the CPUs it sees (0: all its node's); cpulimit: the CPU time it may use, in CPUs (0: no limit)
			"cores": int(config.get("cores") or 0), "cpulimit": float(config.get("cpulimit") or 0),
			"memory_mb": int(config.get("memory") or 0), "swap_mb": int(config.get("swap") or 0), "disks": guest_disks(config),
			"node_cpus": node_cpus_of(settings, guest["node"], connection)}
	path = f"/nodes/{guest['node']}/qemu/{guest['vmid']}"
	config = call(settings, "GET", f"{path}/config", connection=connection) or {}
	pending = call(settings, "GET", f"{path}/pending", connection=connection) or []
	plugged = hotplugged(config)
	waiting = {item["key"]: {"now": item.get("value"), "then": item.get("pending")} for item in pending
		if isinstance(item, dict) and item.get("key") in HARDWARE_KEYS and "pending" in item}
	# Its CPUs now and after its restart: those in use and the most it has room for (vcpus unset is all of them)
	then = {**config, **{key: item["then"] for key, item in waiting.items()}}
	cpus = lambda values: (int(values.get("vcpus") or 0) or int(values.get("sockets") or 1) * int(values.get("cores") or 1),
		int(values.get("sockets") or 1) * int(values.get("cores") or 1))
	(vcpus, max_cpus), (vcpus_then, max_then) = cpus(config), cpus(then)
	return {"kind": "qemu", "vmid": guest["vmid"], "node": guest["node"], "name": guest.get("name", ""),
		"cpu_hotplug": "cpu" in plugged, "memory_hotplug": "memory" in plugged,
		"vcpus": vcpus, "max_cpus": max_cpus, "vcpus_then": vcpus_then, "max_cpus_then": max_then,
		"node_cpus": node_cpus_of(settings, guest["node"], connection),
		"memory_mb": int(config.get("memory") or 0), "disks": guest_disks(config), "waiting": waiting,
		"changing": changing(settings, guest, connection)}


def changing(settings, guest, connection=None):
	"""Whether a change of a VM's config still runs in Proxmox: memory given back while it runs is emptied out of it
	first, which takes a while (Harbor does not change it again meanwhile)"""
	try:
		active = call(settings, "GET", f"/nodes/{guest['node']}/tasks?vmid={guest['vmid']}&source=active", connection=connection) or []
	except ProxmoxError:
		return False
	return any(isinstance(task, dict) and task.get("type") == "qmconfig" for task in active)


def guest_disks(config):
	"""A VM's or container's disks, by their key and size in GB: [{key, size_gb}] (no CD drive, cloud-init drive or disk
	left unused)"""
	found = []
	for key in sorted(config):
		value = str(config[key])
		if re.fullmatch(r"(scsi|virtio|sata|ide)\d+|rootfs|mp\d+", key) and "media=cdrom" not in value and "cloudinit" not in value:
			size = disk_size(value)
			if size:
				found.append({"key": key, "size_gb": round(size, 1)})
	return found


def resize(settings, guest, cpus=0, memory_mb=0, disks=None, connection=None, swap_mb=None, patience=5, sleep=time.sleep):
	"""A VM's or container's CPUs, memory and disks changed from Harbor (harbor's Change… on Health): what hotplug takes
	while it runs at once, the rest at its restart. Disks only grow. Less memory is given back while it runs, which takes
	Proxmox a while: waited for a few seconds (`patience`), what it says at once taken in, then left to it in the
	background (busy). Its hardware as it is then"""
	found = hardware(settings, guest, connection)
	kind, path = guest["kind"], f"/nodes/{guest['node']}/{guest['kind']}/{guest['vmid']}"
	body = {}
	if kind == "qemu":
		config = call(settings, "GET", f"{path}/config", connection=connection) or {}
		sockets = int(config.get("sockets") or 1)
		if cpus and cpus != found["vcpus"]:
			if found["cpu_hotplug"]:
				# Past its room: room made for them, laid out as its node's, in use at its restart (Health says it waits)
				if cpus > found["max_cpus"]:
					body.update(cpu_room(cpus, cpus, node_topology(settings, guest["node"], connection)))
				else:
					body["vcpus"] = cpus
			else:
				if cpus % sockets:
					raise ProxmoxError(f"It has {sockets} sockets: give a number of CPUs they share evenly.")
				body["cores"] = cpus // sockets
				if config.get("vcpus"):
					body["vcpus"] = cpus
		if memory_mb and memory_mb != found["memory_mb"]:
			if found["memory_hotplug"] and hotplug_memory_problem(memory_mb):
				raise ProxmoxError(hotplug_memory_problem(memory_mb))
			body["memory"] = memory_mb
	else:
		# A container's CPUs as it has them: its CPU time limit while it sees all its node's (cores unlimited, kept so), else
		# those it sees, its limit along with them where it has one
		if cpus and cpus != (found["cores"] or (-(-found["cpulimit"] // 1) if found["cpulimit"] else 0)):
			if found["cores"]:
				body["cores"] = cpus
				if found["cpulimit"]:
					body["cpulimit"] = cpus
			else:
				body["cpulimit"] = cpus
		if memory_mb and memory_mb != found["memory_mb"]:
			body["memory"] = memory_mb
		# A container's swap (a VM's is its own, in it): 0 none
		if swap_mb is not None and swap_mb != found["swap_mb"]:
			body["swap"] = swap_mb
	if found.get("node_cpus") and cpus > found["node_cpus"]:
		raise ProxmoxError(f"Its node has {found['node_cpus']} CPUs: no more.")
	sizes = {item["key"]: item["size_gb"] for item in found["disks"]}
	grown = {}
	for key, size in (disks or {}).items():
		if key not in sizes:
			raise ProxmoxError(f"It has no disk {key}.")
		if size < sizes[key]:
			raise ProxmoxError(f"A disk only grows: {key} has {sizes[key]:g} GB.")
		if size > sizes[key]:
			grown[key] = size
	busy = False
	if body and kind == "qemu":
		if found.get("changing") and "memory" in body:
			raise ProxmoxError("Proxmox is still giving its memory back: change it again when that is done.")
		# As a task of Proxmox's (POST): memory given back is emptied out of the VM first, in the background
		try:
			upid = call(settings, "POST", f"{path}/config", body, connection)
			if isinstance(upid, str) and upid.startswith("UPID:"):
				wait(settings, guest["node"], upid, timeout=patience, connection=connection, sleep=sleep)
		except ProxmoxError as error:
			# Still emptying: Proxmox goes on with it in the background, and Health shows it when it is done
			if "did not end in time" in str(error):
				busy = True
			# What it could not take while it runs (CPUs past its room) Proxmox keeps in its pending config, and says as a
			# hotplug problem: it waits for its reboot, which Health then offers
			elif not waits_for_reboot(body, settings, path, connection):
				raise
	elif body:
		call(settings, "PUT", f"{path}/config", body, connection)
	for key, size in grown.items():
		upid = call(settings, "PUT", f"{path}/resize", {"disk": key, "size": f"{int(size)}G"}, connection)
		# A container's resize is a task of its own: waited for, as its filesystem grows in it
		if isinstance(upid, str) and upid.startswith("UPID:"):
			wait(settings, guest["node"], upid, connection=connection)
	return {**hardware(settings, guest, connection), **({"busy": True} if busy else {})}


def waits_for_reboot(body, settings, path, connection=None):
	"""Whether what Proxmox would not hotplug was kept in a VM's pending config for its reboot: each key of body it took
	is now or waits"""
	config = call(settings, "GET", f"{path}/config", connection=connection) or {}
	pending = {item["key"]: item.get("pending") for item in call(settings, "GET", f"{path}/pending", connection=connection) or []
		if isinstance(item, dict) and "pending" in item}
	return all(str(pending.get(key, config.get(key))) == str(value) for key, value in body.items())


def restart(settings, guest, connection=None):
	"""A VM or container restarted by Proxmox, as its Reboot button does: shut down and started again, so what waits in
	its config for a restart (CPUs, sockets, hotplug) is taken in. A restart inside it keeps its VM running, and takes
	none of it. Proxmox's task, not waited for"""
	return call(settings, "POST", f"/nodes/{guest['node']}/{guest['kind']}/{guest['vmid']}/status/reboot", {}, connection)


def node_topology(settings, node, connection=None):
	"""A node's CPUs (its threads, as a VM's CPUs count) and the sockets they sit in: {cpus, sockets} (0: not known)"""
	info = (call(settings, "GET", f"/nodes/{node}/status", connection=connection) or {}).get("cpuinfo") or {}
	return {"cpus": int(info.get("cpus") or 0), "sockets": int(info.get("sockets") or 0)}


def node_cpus_of(settings, node, connection=None):
	"""The CPUs a node has (0: not known)"""
	return node_topology(settings, node, connection)["cpus"]


def suggested_room(in_use, node_cpus):
	"""The most CPUs a VM gets room for, when none is chosen: twice those in use, no more than its node has"""
	return max(in_use, min(in_use * 2, node_cpus or in_use * 2))


def cpu_room(vcpus, max_cpus, node):
	"""Room for up to max_cpus CPUs added while it runs, laid out as its node's are: in one socket while they fit in one
	of the node's, else over as many of its sockets as they need (128 on a node of 2 × 64: 2 sockets of 64), so NUMA
	keeps a VM's memory by the CPUs that use it. vcpus those in use. {sockets, cores, vcpus}"""
	per_socket = node["cpus"] // node["sockets"] if node.get("cpus") and node.get("sockets") else 0
	sockets = min(node["sockets"], -(-max_cpus // per_socket)) if per_socket and max_cpus > per_socket else 1
	return {"sockets": sockets, "cores": -(-max_cpus // sockets), "vcpus": vcpus}


def hotplug_memory(memory_mb):
	"""The memory a VM with memory hotplug can be started with, at or above memory_mb (MB). Proxmox gives it 1 GB at
	start and the rest as DIMMs: 32 of 512 MB, then 32 of 1 GB, 2 GB, 4 GB and so on, each band after the one before. So
	up to 17 GB any 512 MB, up to 49 GB any GB, up to 113 GB odd GB only (51, 53 … 65), then 4 GB apart. Any other size
	and it is refused at its start: "memory size (65536) must be aligned to 2048 for hotplugging", as prod-01 was"""
	total, dimm = 1024, 512
	if memory_mb <= total:
		return total
	for _ in range(8):
		for _ in range(32):
			total += dimm
			if total >= memory_mb:
				return total
		dimm *= 2
	return total


def hotplug_memory_problem(memory_mb):
	"""What is wrong with a VM's memory under memory hotplug: "" where Proxmox can start it with it"""
	if hotplug_memory(memory_mb) == memory_mb:
		return ""
	above = hotplug_memory(memory_mb)
	below = max((size for size in (hotplug_memory(each) for each in range(1024, memory_mb, 512)) if size < memory_mb), default=1024)
	gb = lambda mb: f"{mb / 1024:g}"
	return f"With memory hotplug Proxmox starts it with {gb(below)} or {gb(above)} GB, not {gb(memory_mb)}."


def hotplug_config(config, max_cpus, node):
	"""What a VM's config gets for CPUs and memory to be added while it runs: hotplug and NUMA, and room for up to max_cpus
	CPUs laid out as its node's (cpu_room), its CPUs in use as now. In effect after its next restart"""
	sockets, cores = int(config.get("sockets") or 1), int(config.get("cores") or 1)
	body = {"hotplug": HOTPLUG, "numa": 1, **cpu_room(int(config.get("vcpus") or sockets * cores), max_cpus, node)}
	# Its memory as hotplug can start it with: raised to the next size it takes (64 GB to 65), else it would not start
	memory = int(str(config.get("memory") or 0).split(",")[0].removeprefix("current=") or 0)
	if memory and hotplug_memory(memory) != memory:
		body["memory"] = hotplug_memory(memory)
	return body


def hotplug_refused(error):
	"""What to do when Proxmox would not set a VM's hotplug: Harbor's role there made before it needed VM.Config.HWType"""
	if "HWType" in str(error):
		return ("Hotplug was not turned on: Harbor's role in Proxmox may not set it yet. In Servers, Proxmox, Change…, choose "
			"Root login and save: Harbor brings its role up to date.")
	return f"Hotplug was not turned on: {error}"


def enable_hotplug(settings, guest, connection=None, max_cpus=0):
	"""Hotplug of CPUs and memory turned on for a VM (hotplug_config): its config changed, its restart left to whoever
	chooses when. Its hardware as it is then"""
	if guest["kind"] != "qemu":
		raise ProxmoxError("A container takes more CPUs and memory while it runs already.")
	path = f"/nodes/{guest['node']}/qemu/{guest['vmid']}"
	config = call(settings, "GET", f"{path}/config", connection=connection) or {}
	# The most it may get: as chosen (no more than its node has), else suggested_room
	sockets, cores = int(config.get("sockets") or 1), int(config.get("cores") or 1)
	in_use = int(config.get("vcpus") or sockets * cores)
	node = node_topology(settings, guest["node"], connection)
	node_cpus = node["cpus"]
	if max_cpus and node_cpus and max_cpus > node_cpus:
		raise ProxmoxError(f"Its node has {node_cpus} CPUs: room for more is not possible.")
	if max_cpus and max_cpus < in_use:
		raise ProxmoxError(f"It has {in_use} CPUs in use: room for fewer is not possible.")
	body = hotplug_config(config, max_cpus or suggested_room(in_use, node_cpus), node)
	try:
		call(settings, "PUT", f"{path}/config", body, connection)
	except ProxmoxError as error:
		raise ProxmoxError(hotplug_refused(error).removeprefix("Hotplug was not turned on: ")) from None
	# Its memory raised to a size hotplug starts it with (64 GB to 65): said
	return {**hardware(settings, guest, connection), **({"memory_raised_to": body["memory"]} if "memory" in body else {})}


def migrate(system, name, node, connection=None):
	"""harbor servers proxmox-migrate NAME --node NODE: the server's VM moved to another node while it runs (live), or its
	container moved with a short restart"""
	from harbor.core.system import Stop
	from harbor.server import servers
	settings = load(system.path(str(SETTINGS)))
	if not settings:
		raise Stop("No Proxmox cluster is connected (Servers, Proxmox).")
	if not NODE.fullmatch(node or ""):
		raise Stop("Choose the node it goes to.")
	if name == "this":
		addresses = system.output("hostname", "-I", check=False).split()
		host, label = (addresses[0] if addresses else ""), system.output("hostname", check=False) or "this server"
	else:
		host, label = servers.server(system, name)["host"], name
	system.plan([f"Find {label} in Proxmox", f"Move {label} to {node}"])
	system.step(f"Find {label} in Proxmox")
	try:
		guest = find_guest(settings, host, connection)
		if not guest:
			raise Stop(f"Proxmox gives no VM or container the address of {label} ({host}).")
		if guest["node"] == node:
			raise Stop(f"{label} runs on {node} already.")
		if node not in nodes(settings, connection):
			raise Stop(f"{node} is not online.")
		system.step(f"Move {label} to {node}")
		live = guest["kind"] == "qemu"
		body = {"target": node, **({"online": 1} if live and guest.get("status") == "running" else {}),
			**({"restart": 1} if not live and guest.get("status") == "running" else {})}
		upid = call(settings, "POST", f"/nodes/{guest['node']}/{guest['kind']}/{guest['vmid']}/migrate", body, connection)
		started = time.monotonic()

		def tick():
			minutes, seconds = divmod(int(time.monotonic() - started), 60)
			system.detail(f"{'Live, while it runs' if live else 'Restarted on the other node'} · {minutes} min {seconds:02d} s")
		wait(settings, guest["node"], upid, timeout=3600, connection=connection, sleep=lambda seconds: (tick(), system.sleep(seconds)))
	except ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	system.say(f"{label} runs on {node} now ({'live: it did not stop' if live else 'it was restarted there'}).")


def node_loads(settings, connection=None):
	"""Each node online, how busy it is now: {node: {cpu (percent), free (bytes of memory)}}"""
	found = {}
	for item in call(settings, "GET", "/cluster/resources?type=node", connection=connection) or []:
		if isinstance(item, dict) and item.get("status") == "online" and item.get("node"):
			found[item["node"]] = {"cpu": round(float(item.get("cpu") or 0) * 100, 1), "free": max(0, int(item.get("maxmem") or 0) - int(item.get("mem") or 0))}
	return found
