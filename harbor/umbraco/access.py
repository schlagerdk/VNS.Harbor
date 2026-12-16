"""What a site's Umbraco users may do with Harbor in its backoffice: chosen in Harbor, for each environment.

  /var/lib/harbor/sites/<site>/umbraco-access.json   {environment: {Umbraco user's key: {rights, ai, name}}} (0600)

A user on main with everywhere (and their email) was given the same on every environment (Save for, All environments): it
is remembered, and over as soon as they are given something else on one of them.

The VNS.Harbor package names the Umbraco user of every call by their key (a name or an email can be given to another),
and Harbor answers by what is kept here. Nobody has anything until it is given, an Umbraco administrator neither, and it
is each environment's own: what is given on Test is nothing on Production, also with the same users in both databases.

  sync.see         what is synced and what is not, and what differs, with no way to start a sync
  sync.history     the syncs from and to the site, and the files each changed
  sync.settings    sync settings to another environment, and see what differs in them
  sync.data        the same for content, media and dictionary
  changes.see      what changed in the site's templates, views, scripts and stylesheets, and their versions
  changes.accept   accept a change, or roll a file back (gives changes.see)
  ai               Harbor AI, as the Harbor user it is given with: their chats and their rights on the site
"""
from contextlib import contextmanager
import fcntl

from harbor.state.store import STATE, read_json, write_json
from harbor.umbraco.ai import KEY

RIGHTS = ("sync.see", "sync.history", "sync.settings", "sync.data", "changes.see", "changes.accept")
USERS_KEPT = 2000


def path(system, site):
	return system.path(f"{STATE}/{site}/umbraco-access.json")


def _read(system, site):
	found = read_json(path(system, site))
	return found if isinstance(found, dict) else {}


@contextmanager
def _changing(system, site):
	"""The site's record to change, written when done, one at a time"""
	target = path(system, site)
	target.parent.mkdir(parents=True, exist_ok=True)
	with open(target.with_suffix(".lock"), "w", encoding="utf-8") as lock:
		fcntl.flock(lock, fcntl.LOCK_EX)
		found = _read(system, site)
		yield found
		write_json(target, found, private=True)


def chosen(system, site, environment):
	"""Whether the access of an environment has been chosen here: then a package too old to name its user gets nothing"""
	return environment in _read(system, site)


def users(system, site, environment):
	"""Who has something on an environment: {key: {rights, ai, name}}"""
	found = _read(system, site).get(environment)
	return found if isinstance(found, dict) else {}


def rights(system, site, environment, key):
	"""What an Umbraco user may do on an environment, as a set of RIGHTS"""
	if not KEY.fullmatch(str(key)):
		return set()
	given = users(system, site, environment).get(key) or {}
	return set(given.get("rights") or []) & set(RIGHTS)


def ai_user(system, site, environment, key):
	"""The Harbor user whose AI an Umbraco user was given, or "" """
	if not KEY.fullmatch(str(key)):
		return ""
	return (users(system, site, environment).get(key) or {}).get("ai") or ""


def clean(given):
	"""The access of an environment as it is kept, from what was sent: {key: {rights, ai, name}}; ValueError when it is not
	that. One with nothing is left out"""
	if not isinstance(given, dict) or len(given) > USERS_KEPT:
		raise ValueError("Send the users and what each may do.")
	found = {}
	for key, item in given.items():
		if not KEY.fullmatch(str(key)) or not isinstance(item, dict) or not isinstance(item.get("rights", []), list):
			raise ValueError("Send the users and what each may do.")
		wanted = item.get("rights", [])
		if any(right not in RIGHTS for right in wanted):
			raise ValueError("Unknown access.")
		ai = item.get("ai") or ""
		if not isinstance(ai, str):
			raise ValueError("Unknown Harbor user.")
		# A change is accepted by someone who sees it
		wanted = [right for right in RIGHTS if right in wanted or right == "changes.see" and "changes.accept" in wanted]
		everywhere = item.get("everywhere") is True
		if wanted or ai or everywhere:
			text = lambda value, most: "".join(ch for ch in str(value or "") if ch.isprintable()).strip()[:most]  # noqa: E731
			found[key] = {"rights": wanted, "ai": ai, "name": text(item.get("name"), 80), **({"everywhere": True, "email": text(item.get("email"), 254)} if everywhere else {})}
	return found


def set_users(system, site, environment, given):
	"""The access of an environment, in place of what it was. Returns (before, now)"""
	now = clean(given)
	with _changing(system, site) as found:
		before = found.get(environment) if isinstance(found.get(environment), dict) else {}
		found[environment] = now
	return before, now


def follows(system, site, key, email=""):
	"""The key on main of the user another environment's user was given the same as (All environments), or "" """
	email = str(email or "").strip().casefold()
	return next((mine for mine, item in users(system, site, "main").items()
	             if item.get("everywhere") and (mine == key or email and str(item.get("email") or "").casefold() == email)), "")


def part(system, site, key, email=""):
	"""They were given something else on one environment: no longer the same on all, so main says This environment"""
	mine = follows(system, site, key, email)
	if mine:
		with _changing(system, site) as found:
			item = found["main"][mine]
			item.pop("everywhere", None)
			item.pop("email", None)
			if not item.get("rights") and not item.get("ai"):
				found["main"].pop(mine)
	return mine


def forget(system, site, environment):
	"""An environment removed: one made later under its id starts with nobody"""
	if chosen(system, site, environment):
		with _changing(system, site) as found:
			found.pop(environment, None)
