"""A domain's DNS moved between Simply.com and Cloudflare (harbor dns move): its records made on the other side first,
DNSSEC taken off at the registry, then its name servers set there. The domain stays registered at Simply.com; only
where its DNS is answered from moves. The admin's DNS page starts it, its steps shown in a window as it goes.

The accounts are Harbor's secrets (lib/simply.py, lib/cloudflare.py): this runs as root, as the admin's tasks do.
"""
import importlib.util

from harbor.core.paths import LIB
from harbor.core.system import Stop


def _lib(name):
	spec = importlib.util.spec_from_file_location(f"harbor_dns_{name}", LIB / f"{name}.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def _zone_named(cloudflare, settings, name):
	"""Its zone in Cloudflare, by its name as Cloudflare writes it (punycode), read fresh: None when it is not there"""
	return next((item for item in cloudflare.zones(settings) if item["name"].lower() == name.lower()), None)


def move(system, name, to, account=""):
	"""name: the domain as Simply.com has it; to: "cloudflare" or "simply"; account: the Cloudflare account a domain not
	there yet is added to"""
	simply, cloudflare = _lib("simply"), _lib("cloudflare")
	simply_settings, cloudflare_settings = simply.load(), cloudflare.load()
	if not simply_settings:
		raise Stop("No Simply.com account is set up (Settings, DNS).")
	if not cloudflare_settings:
		raise Stop("No Cloudflare account is set up (Settings, DNS).")
	try:
		product = simply.product_of(simply_settings, name)
		if not product:
			raise Stop(f"{name} is not in the Simply.com account.")
		domain = product["name"]
		zone = _zone_named(cloudflare, cloudflare_settings, domain)
		if to == "cloudflare":
			_to_cloudflare(system, simply, cloudflare, simply_settings, cloudflare_settings, product, zone, account)
		elif to == "simply":
			if not zone:
				raise Stop(f"{domain} is not in Cloudflare: its DNS is not there to move back.")
			_to_simply(system, simply, cloudflare, simply_settings, cloudflare_settings, product, zone)
		else:
			raise Stop("Move it to cloudflare or simply.")
	except (simply.SimplyError, cloudflare.CloudflareError) as error:
		raise Stop(str(error)) from None
	except ValueError as error:
		raise Stop(str(error)) from None


# How long the registry is waited for: DNSSEC taken off, and its name servers taken while it is still busy with that
WAITS, WAIT = 18, 10


def _dnssec_off(system, simply, settings, product):
	"""DNSSEC taken off at the registry, and waited for until the registry no longer has its keys: a .dk registry takes
	a little while, and takes no new name servers before it is done"""
	simply.remove_dnssec(settings, product["object"])
	for _ in range(WAITS):
		if not simply.dnssec_keys(settings, product["object"]):
			return
		system.say("The registry is still taking DNSSEC off: waiting")
		system.sleep(WAIT)
	raise Stop("The registry has not taken DNSSEC off yet, so the name servers are not moved: try again in a few minutes.")


def _set_servers(system, simply, settings, product, servers):
	"""The name servers set at the registry; one still busy (locked for a moment after DNSSEC went) asked again"""
	for attempt in range(WAITS):
		try:
			simply.set_name_servers(settings, product["object"], servers)
			return
		except simply.SimplyError as error:
			if " 409" not in str(error) or attempt == WAITS - 1:
				raise
			system.say(f"The registry is busy with the domain ({error}): asking again")
			system.sleep(WAIT)


def _made(system, made, there, left):
	for body in there:
		system.say(f"There already: {body['type']} {body['name']}")
	for item in left:
		system.say(f"Not copied, no place for it there: {item.get('type')} {item.get('name') or '@'}")


def _to_cloudflare(system, simply, cloudflare, simply_settings, cloudflare_settings, product, zone, account):
	domain = product["name"]
	add, records, dnssec = f"Add {domain} to Cloudflare", "Make the records Simply.com has in Cloudflare", "Take DNSSEC off at the registry"
	servers, look = "Set its name servers to Cloudflare's at the registry", "Ask Cloudflare to look at it now"
	system.plan([add, records, dnssec, servers, look])
	if zone:
		system.skip(add)
		system.say(f"{domain} is in Cloudflare already ({zone.get('status') or 'pending'})")
	else:
		system.step(add)
		if not account:
			raise Stop("Choose the Cloudflare account to add it to.")
		zone = cloudflare.add_zone(cloudflare_settings, domain, account, True)
	system.step(records)
	make, there, left = simply.plan(simply.records(simply_settings, product["object"]), cloudflare.records(cloudflare_settings, zone["id"]), domain)
	failed = []
	for body in make:
		try:
			cloudflare.create(cloudflare_settings, zone["id"], body)
			system.say(f"Made {body['type']} {body['name']}")
		except cloudflare.CloudflareError as error:
			failed.append(f"{body['type']} {body['name']}: {error}")
	_made(system, make, there, left)
	if failed:
		# Its name servers are not moved while a record is missing in Cloudflare: the domain would lose it
		raise Stop("Cloudflare did not take every record, so the name servers are not moved: " + "; ".join(failed))
	if simply.dnssec_keys(simply_settings, product["object"]):
		system.step(dnssec)
		_dnssec_off(system, simply, simply_settings, product)
	else:
		system.skip(dnssec)
	names = zone.get("name_servers") or []
	if len(names) < 2:
		raise Stop("Cloudflare has not given the domain its name servers yet: try again in a minute.")
	system.step(servers)
	_set_servers(system, simply, simply_settings, product, names)
	system.say("Name servers: " + ", ".join(names))
	system.step(look)
	try:
		cloudflare.activation_check(cloudflare_settings, zone["id"])
	except (cloudflare.CloudflareError, ValueError) as error:
		system.say(f"Cloudflare looks by itself: {error}")
	system.say("Cloudflare takes over once the registry has it, usually within an hour or two. DNSSEC can be turned on again then.")


def _to_simply(system, simply, cloudflare, simply_settings, cloudflare_settings, product, zone):
	domain = product["name"]
	records, dnssec, servers = "Make the records Cloudflare has at Simply.com", "Take Cloudflare's DNSSEC off at the registry", "Set its name servers to Simply.com's at the registry"
	system.plan([records, dnssec, servers])
	system.step(records)
	there_now = simply.records(simply_settings, product["object"])
	make, there, left = simply.plan_back(cloudflare.records(cloudflare_settings, zone["id"]), there_now, domain)
	failed = []
	for body in make:
		try:
			simply.create_record(simply_settings, product["object"], body)
			system.say(f"Made {body['type']} {body['name']}")
		except simply.SimplyError as error:
			failed.append(f"{body['type']} {body['name']}: {error}")
	_made(system, make, there, left)
	if failed:
		raise Stop("Simply.com did not take every record, so the name servers are not moved: " + "; ".join(failed))
	if simply.dnssec_keys(simply_settings, product["object"]):
		system.step(dnssec)
		_dnssec_off(system, simply, simply_settings, product)
	else:
		system.skip(dnssec)
	system.step(servers)
	_set_servers(system, simply, simply_settings, product, simply.SIMPLY_NAME_SERVERS)
	system.say("Name servers: " + ", ".join(simply.SIMPLY_NAME_SERVERS))
	system.say(f"Its zone in Cloudflare is left: remove {domain} there once the move is seen to work.")
