"""Who may reach a site (Blocking on its card): a few lines in the site's own Apache config, put there while it has
rules and taken away when it has none, use the server-wide HarborGate macro (templates/apache/vns-gate.conf), which
asks lib/gate.py about each request (a RewriteMap program, run as www-data) and answers as it says: 403, 404, or sent
to another address. A site without rules is not changed. Let's Encrypt's checks and Harbor's offline page are never
kept out.

  harbor site gate SITE          the lines put in the site's config (again, when they are missing)
  harbor site gate SITE --off    taken away
"""
import re

from harbor.core.paths import LIB
from harbor.core.system import Stop

FOLDER = "/var/lib/harbor/gate"
WRAPPER = "/usr/local/sbin/harbor-gate"
START = "# Harbor: who may reach this site (Blocking on its card)"
END = "# Harbor: end of who may reach this site"
BLOCK = re.compile(r"(?m)^[ \t]*" + re.escape(START) + r"\n.*?^[ \t]*" + re.escape(END) + r"\n", re.S)
NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{0,252}$")


def config(system, name):
	return system.path(f"/etc/apache2/sites-available/{name}.conf")


def with_gate(text, name, page=False):
	"""The site's config with the lines in each of its hosts, once: the server-wide HarborGate macro
	(templates/apache/vns-gate.conf) used with the site's name, and the No access page for those it keeps out"""
	text = BLOCK.sub("", text)
	lines = (START, f"Use HarborGate {name}", *(["ErrorDocument 403 /vns-offline/no-access.html"] if page else []), END)
	block = "".join(f"  {line}\n" for line in lines)
	return re.sub(r"(?m)^([ \t]*ServerName[ \t].*\n)", lambda match: match.group(1) + block, text)


def install_macro(system):
	"""The HarborGate macro in place and Apache's mod_macro on (as the server-wide configs install them), for a server
	whose configs are from before it"""
	available = system.path("/etc/apache2/conf-available/vns-gate.conf")
	source = LIB.parent / "templates/apache/vns-gate.conf"
	if not available.is_file() or available.read_text() != source.read_text():
		available.parent.mkdir(parents=True, exist_ok=True)
		available.write_text(source.read_text())
		available.chmod(0o644)
	system.run("a2enmod", "-q", "macro", capture=True)
	system.run("a2enconf", "-q", "vns-gate", capture=True)


def shows_page(system, name):
	"""Whether those the site keeps out get Harbor's No access page (its rules say so)"""
	import json
	try:
		return json.loads(system.path(f"{FOLDER}/{name}.json").read_text()).get("response") == "page"
	except (OSError, ValueError, AttributeError):
		return False


def without_gate(text):
	return BLOCK.sub("", text)


def gated(text):
	"""Whether the site is kept to its rules by the lines of this Harbor (older ones are put in again)"""
	found = BLOCK.search(text)
	return bool(found and "Use HarborGate " in found.group(0))


def apply(system, name, on=True):
	"""The lines put in the site's config (on) or taken away; one Apache refuses is taken back"""
	if not NAME.fullmatch(name or ""):
		raise Stop(f"Not a site's name: {name}")
	path = config(system, name)
	if not path.is_file():
		raise Stop(f"{name} has no Apache config here.")
	before = path.read_text()
	page = shows_page(system, name)
	text = with_gate(before, name, page) if on else without_gate(before)
	if on:
		folder = system.path(FOLDER)
		folder.mkdir(parents=True, exist_ok=True)
		folder.chmod(0o755)
		wrapper = system.path(WRAPPER)
		wrapper.write_text(f"#!/bin/sh\nexec /usr/bin/python3 -s {LIB}/gate.py\n")
		wrapper.chmod(0o755)
		if page:
			from harbor.install.admin import install_no_access_page
			install_no_access_page(system)
		install_macro(system)
	if text == before:
		system.say(f"{name}: {'kept to its rules' if on else 'no rules'} already.")
		return
	system.plan([f"{'Keep' if on else 'Stop keeping'} {name} to its Blocking rules"])
	system.step(f"{'Keep' if on else 'Stop keeping'} {name} to its Blocking rules")
	if on:
		system.run("a2enmod", "-q", "rewrite", capture=True)
	path.write_text(text)
	if not system.run("apache2ctl", "configtest", check=False, capture=True).ok:
		path.write_text(before)
		raise Stop("Apache refused the change, so it is taken back.")
	if system.run("systemctl", "is-active", "--quiet", "apache2", check=False).ok:
		system.run("systemctl", "reload", "apache2")
	system.say(f"{name} is kept to its Blocking rules." if on else f"{name} is no longer kept to Blocking rules.")
