"""Who may reach a site (Blocking on its card): Apache asks this program about each request to a site with rules
(RewriteMap prg, in the site's own config), one line in and one out:

  in:   site;REMOTE_ADDR;CF-Connecting-IP;X-Forwarded-For   (never |: mod_rewrite's ${map:key|default})
  out:  ok, or what a visitor kept out gets: deny (403, Harbor's No access page when the site's config says so),
        notfound (404), or go <address> (sent there)

The visitor is the address that connected, but behind Cloudflare's proxy Cloudflare's CF-Connecting-IP (taken only
from Cloudflare's own addresses), and behind a proxy on this server X-Forwarded-For's last address: from anyone
else either header could name any address. An address always allowed is let in; one blocked, or in a country or
region kept out (but for a country taken off again in it), is not. Anything not known (no rules, no database, an
address not found) lets the visitor in, and so does Apache when this program does not answer.

  /var/lib/harbor/gate/<site>.json   a site's rules, read again when they change
"""
import ipaddress
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geoip  # noqa: E402

FOLDER = Path("/var/lib/harbor/gate")
# Cloudflare's own addresses (www.cloudflare.com/ips), as the admin site trusts them (harbor/install/admin.py)
CLOUDFLARE = tuple(ipaddress.ip_network(network) for network in (
	"173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
	"190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
	"104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
	"2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32"))
CACHE = {}
TARGET = re.compile(r"https?://[^\s\"'<>\\]+")


def address(text):
	"""An IP address, an IPv4 one written as IPv6 as IPv4, or None"""
	try:
		found = ipaddress.ip_address(str(text or "").strip())
	except ValueError:
		return None
	return found.ipv4_mapped if found.version == 6 and found.ipv4_mapped else found


def visitor(remote, cloudflare="", forwarded=""):
	"""The visitor's own address: Cloudflare's word for it from Cloudflare, a proxy's on this server from that proxy,
	else the address that connected"""
	here = address(remote)
	if here is None:
		return None
	if any(here in network for network in CLOUDFLARE):
		return address(cloudflare) or here
	if here.is_loopback and forwarded:
		return address(forwarded.split(",")[-1]) or here
	return here


def networks(items):
	found = []
	for item in items or []:
		try:
			found.append(ipaddress.ip_network(str(item.get("address") if isinstance(item, dict) else item).strip(), strict=False))
		except ValueError:
			continue
	return found


def rules(site, folder=FOLDER):
	"""A site's rules, kept until its file changes; None when it has none"""
	path = Path(folder) / f"{site}.json"
	try:
		stamp = path.stat().st_mtime_ns
	except OSError:
		return None
	cached = CACHE.get(site)
	if cached and cached[0] == stamp:
		return cached[1]
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	found = {"only": networks(data.get("only")) if data.get("mode") == "only" else None,
	         "countries": set(data.get("countries") or []), "continents": set(data.get("continents") or []),
	         "exempt": set(data.get("exempt") or []), "allow": networks(data.get("allow")), "block": networks(data.get("block")), "kept_out": kept_out(data)}
	CACHE[site] = (stamp, found)
	return found


def kept_out(data):
	"""What a visitor kept out gets, as Apache is told it: deny (403), notfound (404) or go <address>"""
	response, target = data.get("response") or "forbidden", str(data.get("target") or "")
	if response == "notfound":
		return "notfound"
	if response == "redirect" and TARGET.fullmatch(target):
		return f"go {target}"
	return "deny"


def decide(site, remote, cloudflare="", forwarded="", folder=FOLDER, where=geoip.where):
	"""ok, or what a visitor kept out gets (kept_out)"""
	found = rules(site, folder) if "/" not in site and site not in ("", ".", "..") else None
	who = visitor(remote, cloudflare, forwarded)
	if not found or who is None:
		return "ok"
	# Reached from these addresses only: none other, whatever its country
	if found["only"] is not None:
		return "ok" if any(who in network for network in found["only"]) else found["kept_out"]
	if any(who in network for network in found["allow"]):
		return "ok"
	if any(who in network for network in found["block"]):
		return found["kept_out"]
	if found["countries"] or found["continents"]:
		country, continent = where(str(who))
		if (country and country in found["countries"]) or (continent and continent in found["continents"] and country not in found["exempt"]):
			return found["kept_out"]
	return "ok"


def main():
	"""Apache's questions, a line each, answered at once; whatever goes wrong lets the visitor in"""
	while True:
		line = sys.stdin.readline()
		if not line:
			return
		try:
			parts = (line.rstrip("\n").split(";", 3) + ["", "", "", ""])[:4]
			answer = decide(*parts)
		except Exception:  # noqa: BLE001 - Apache waits for an answer to every line
			answer = "ok"
		sys.stdout.write(answer + "\n")
		sys.stdout.flush()


if __name__ == "__main__":
	main()
