"""NetBird on this server (Settings, Software, NetBird; harbor server netbird), in place of ZeroTier for who would rather:
WireGuard between the servers and computers of one account, kept at NetBird or on a NetBird server of one's own.

The client alone, the newest, from NetBird's repository, whose signing key comes with Harbor (templates/apt/netbird.asc).
It joins with a setup key. Its DNS is never taken: NetBird would put itself in resolv.conf, and with it away the server
would find no names. The account's routes to other networks are taken only when they are asked for."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import urllib.parse

from harbor.core.system import Stop

PACKAGE = "netbird"
STATE = "/var/lib/harbor/netbird.json"
KEY = Path(__file__).resolve().parents[2] / "templates/apt/netbird.asc"
KEYRING = "/etc/apt/keyrings/harbor-netbird.asc"
LISTING = "/etc/apt/sources.list.d/harbor-netbird.list"
# What NetBird's own install script writes: the same repository named twice with two keys stops apt
THEIR_LISTINGS = ("/etc/apt/sources.list.d/netbird.list", "/etc/apt/sources.list.d/wiretrustee.list")
CLOUD = "https://api.netbird.io"
KEY_VARIABLE = "HARBOR_NETBIRD_KEY"
SETUP_KEY = re.compile(r"[A-Za-z0-9-]{16,64}")
PQ = ("off", "on", "strict")
# What it says of itself while it belongs to no account
OUTSIDE = ("needslogin", "loginfailed", "sessionexpired", "")


def installed(system):
	"""One removed but not purged is still known to dpkg, by its settings alone: not installed"""
	found = system.run("dpkg", "-s", PACKAGE, check=False, capture=True)
	return found.ok and not re.search(r"(?m)^Status: .*config-files$", found.stdout or "")


def load(system):
	try:
		found = json.loads(system.path(STATE).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		found = {}
	found = found if isinstance(found, dict) else {}
	return {"url": found.get("url", ""), "routes": found.get("routes", ""), "pq": found.get("pq", "")}


def save(system, state):
	path = system.path(STATE)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	temporary.write_text(json.dumps(state) + "\n", encoding="utf-8")
	os.replace(temporary, path)


def server_url(value):
	"""The NetBird server's address, NetBird's own when none is given: https, a name and perhaps a port"""
	value = str(value or "").strip().rstrip("/") or CLOUD
	parts = urllib.parse.urlsplit(value)
	try:
		port = parts.port
	except ValueError:
		port = -1
	if parts.scheme != "https" or not re.fullmatch(r"[A-Za-z0-9.-]+", parts.hostname or "") or port == -1 or parts.path or parts.query or parts.fragment or "@" in parts.netloc:
		raise Stop("Give the NetBird server's address as https://netbird.example.com.")
	return value


def choices(routes, pq):
	if routes not in ("own", "all"):
		raise Stop("Take the peers alone, or the routes to other networks too.")
	if pq not in PQ:
		raise Stop("Post-quantum keys are off, on or strict.")
	return [f"--disable-client-routes={'false' if routes == 'all' else 'true'}", "--disable-dns=true",
		f"--enable-pq-mlkem={'false' if pq == 'off' else 'true'}", f"--pq-mlkem-strict={'true' if pq == 'strict' else 'false'}"]


def read(system):
	"""What the client says of itself; {} when its service does not answer"""
	found = system.run("timeout", "15", "netbird", "status", "--json", check=False, capture=True)
	try:
		said = json.loads(found.stdout) if found.ok else {}
	except ValueError:
		said = {}
	return said if isinstance(said, dict) else {}


def word(said):
	return re.sub(r"[^a-z]", "", str(said.get("daemonStatus") or "").lower())


def status(system):
	"""What Settings shows"""
	if not installed(system):
		return {"installed": False}
	state, said = load(system), read(system)
	peers = [{"name": peer.get("fqdn") or peer.get("netbirdIp") or "", "address": peer.get("netbirdIp") or "", "connected": str(peer.get("status") or "").lower() == "connected",
		"type": peer.get("connectionType") or "", "latency": round((peer.get("latency") or 0) / 1e6)} for peer in (said.get("peers") or {}).get("details") or []]
	return {"installed": True, "version": system.output("dpkg-query", "-W", "-f=${Version}", PACKAGE, check=False), "running": bool(said), "state": word(said),
		"joined": bool(said) and word(said) not in OUTSIDE, "address": str(said.get("netbirdIp") or "").split("/")[0], "name": said.get("fqdn") or "",
		"url": (said.get("management") or {}).get("url") or state["url"], "error": (said.get("management") or {}).get("error") or "",
		"routes": state["routes"], "pq": "off" if not said.get("mlkemEnabled") else "strict" if said.get("mlkemStrict") else "on",
		"peers": sorted(peers, key=lambda peer: (not peer["connected"], peer["name"].lower()))}


def install(system):
	system.plan(["Add NetBird's repository", "Install NetBird"])
	system.step("Add NetBird's repository")
	for path in THEIR_LISTINGS:
		system.path(path).unlink(missing_ok=True)
	for path in (KEYRING, LISTING):
		system.path(path).parent.mkdir(parents=True, exist_ok=True)
	shutil.copyfile(KEY, system.path(KEYRING))
	system.path(KEYRING).chmod(0o644)
	system.path(LISTING).write_text(f"deb [signed-by={KEYRING}] https://pkgs.netbird.io/debian stable main\n")
	system.run("apt-get", "update")
	system.step("Install NetBird")
	# The package starts its service itself
	system.run("apt-get", "install", "-y", PACKAGE, env={"DEBIAN_FRONTEND": "noninteractive"})
	system.say("NetBird is installed. The server is in no network until it is connected.")


def up(system, arguments):
	"""netbird up, which waits for a login in a browser where there is no key: never for long"""
	done = system.run("timeout", "90", "netbird", "up", "--no-browser", *arguments, check=False, capture=True)
	if not done.ok:
		lines = [line for line in (done.stderr or done.stdout).strip().splitlines() if line.strip()]
		raise Stop("NetBird did not answer in time: check the server's address." if done.returncode == 124 else f"NetBird did not connect: {lines[-1] if lines else 'it did not say why'}")
	for _ in range(15):
		if word(read(system)) == "connected":
			return
		system.sleep(1)
	raise Stop("NetBird has started, but is not connected yet. See its state in a moment.")


def connect(system, url="", routes="own", pq="off", key=None):
	"""This server put in an account with a setup key"""
	key = (key if key is not None else os.environ.get(KEY_VARIABLE, "")).strip()
	if not SETUP_KEY.fullmatch(key):
		raise Stop("Paste a setup key from NetBird.")
	url, flags = server_url(url), choices(routes, pq)
	if not installed(system):
		raise Stop("NetBird is not installed.")
	if word(read(system)) not in OUTSIDE:
		raise Stop("This server is in a NetBird account already: take it out first.")
	system.plan(["Connect to NetBird"])
	system.step("Connect to NetBird")
	from harbor.server.apache import own_name
	# In a file only root reads: on the command line every user of the server could see it
	with tempfile.NamedTemporaryFile("w", prefix="harbor-netbird-") as kept:
		kept.write(key)
		kept.flush()
		up(system, ["--management-url", url, "--setup-key-file", kept.name, "--hostname", own_name(system).split(".")[0], *flags])
	save(system, {"url": url, "routes": routes, "pq": pq})
	system.say(f"Connected. This server's address is {status(system)['address']}.")


def change(system, routes, pq):
	"""Its choices changed: it is out of the network for a moment"""
	flags = choices(routes, pq)
	system.plan(["Connect with the new settings"])
	system.step("Connect with the new settings")
	system.run("timeout", "30", "netbird", "down", check=False, capture=True)
	up(system, flags)
	save(system, {**load(system), "routes": routes, "pq": pq})
	system.say("The settings are changed.")


def turn(system, on):
	what = "Start NetBird" if on else "Stop NetBird"
	system.plan([what])
	system.step(what)
	if on:
		system.run("systemctl", "enable", "--now", PACKAGE)
		if word(read(system)) not in OUTSIDE:
			up(system, [])
	else:
		system.run("systemctl", "disable", "--now", PACKAGE)
	system.say("NetBird runs." if on else "NetBird is stopped: this server is out of its network until it is started again.")


def leave(system):
	"""Out of the account: the server is deleted there too"""
	system.plan(["Leave the NetBird account"])
	system.step("Leave the NetBird account")
	system.run("timeout", "30", "netbird", "deregister")
	system.path(STATE).unlink(missing_ok=True)
	system.say("This server is out of the NetBird account.")


def remove(system):
	if not installed(system):
		raise Stop("NetBird is not installed.")
	joined = word(read(system)) not in OUTSIDE
	system.plan([*(["Leave the NetBird account"] if joined else []), "Remove NetBird"])
	if joined:
		system.step("Leave the NetBird account")
		if not system.run("timeout", "30", "netbird", "deregister", check=False, capture=True).ok:
			system.warn("NetBird could not be told: delete this server under Peers there.")
	system.step("Remove NetBird")
	system.run("apt-get", "purge", "-y", PACKAGE, env={"DEBIAN_FRONTEND": "noninteractive"})
	for path in (LISTING, KEYRING, STATE):
		system.path(path).unlink(missing_ok=True)
	shutil.rmtree(system.path("/var/lib/netbird"), ignore_errors=True)
	system.say("NetBird is removed.")
