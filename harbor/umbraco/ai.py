"""Harbor AI in a site's Umbraco backoffice: who may use it there (phase 18).

  /var/lib/harbor/sites/<site>/umbraco-ai.json   per environment: how it is on, the linked users, the open sessions (0600)

The site never decides who may: its token says only which site asks. An Umbraco user is linked to the Harbor user who
came from Harbor with a backoffice login link (a ticket in it, used once), by the Umbraco user's key: a name or an email
can be given to another. That login also opens a session, whose secret only the browser keeps (here its hash).

  mode "harbor": only with such a session
  mode "any":    also as the linked user after an ordinary login
  absent:        off, the default; turned off, its links and sessions are gone
"""
from contextlib import contextmanager
import fcntl
import hashlib
import re
import secrets
import time

from harbor.state.store import STATE, read_json, write_json

MODES = ("harbor", "any")
# A ticket lives as long as the login link it is in, with a little for the site to answer
TICKET = 120
# A session ends after this long, or when it has not been used for a while: a new login from Harbor opens another
SESSION = 12 * 3600
SESSION_IDLE = 2 * 3600
SESSIONS_KEPT = 50
KEY = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def path(system, site):
	return system.path(f"{STATE}/{site}/umbraco-ai.json")


def _hash(secret):
	return hashlib.sha256(str(secret).encode()).hexdigest()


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


def mode(system, site, environment):
	"""How it is on for an environment: "harbor", "any", or "" (off)"""
	found = (_read(system, site).get(environment) or {}).get("mode")
	return found if found in MODES else ""


def set_mode(system, site, environment, wanted):
	"""On (harbor or any) or off (""). Off closes it for everyone and forgets who was linked"""
	if wanted and wanted not in MODES:
		raise ValueError("Unknown choice")
	with _changing(system, site) as found:
		if wanted:
			found.setdefault(environment, {})["mode"] = wanted
		else:
			found.pop(environment, None)


def ticket(system, site, environment, user, version=1, now=None):
	"""What a login link made by a Harbor user carries, to open their session there: used once. "" when it is off"""
	now = time.time() if now is None else now
	made = secrets.token_hex(32)
	with _changing(system, site) as found:
		here = found.get(environment) or {}
		if here.get("mode") not in MODES:
			return ""
		kept = {key: item for key, item in (here.get("tickets") or {}).items() if item["until"] > now}
		here["tickets"] = {**kept, _hash(made): {"user": user, "version": version, "until": now + TICKET}}
	return made


def open_session(system, site, environment, given, key, name="", now=None):
	"""The site logged an Umbraco user in with a ticket: that user is linked to the Harbor user who made it (one linked to
	another Harbor user stays theirs), and their session is open. (its secret, the Harbor user), or None"""
	now = time.time() if now is None else now
	if not KEY.fullmatch(str(key)):
		return None
	with _changing(system, site) as found:
		here = found.get(environment) or {}
		ticket = (here.get("tickets") or {}).pop(_hash(given), None)
		if here.get("mode") not in MODES or not ticket or ticket["until"] <= now:
			return None
		name = "".join(ch for ch in str(name or "") if ch.isprintable()).strip()[:80]
		links = here.setdefault("links", {})
		if links.get(key, {}).get("user", ticket["user"]) == ticket["user"]:
			links[key] = {"user": ticket["user"], "name": name, "at": int(now)}
		made = secrets.token_hex(32)
		live = sorted(((item["at"], each, item) for each, item in (here.get("sessions") or {}).items() if _live(item, now)), key=lambda item: item[:2])
		here["sessions"] = {each: item for _, each, item in live[-(SESSIONS_KEPT - 1):]}
		here["sessions"][_hash(made)] = {"user": ticket["user"], "version": ticket["version"], "key": key, "at": now, "used": now}
	return made, ticket["user"]


def _live(item, now):
	return now - item["at"] < SESSION and now - item["used"] < SESSION_IDLE


def who(system, site, environment, key, session="", now=None):
	"""Which Harbor user an Umbraco user is here: {user, version, how}, or None. By their session (version: the Harbor
	user's when it was opened, so a new password there ends it), else, where an ordinary login is enough, by their link"""
	now = time.time() if now is None else now
	here = _read(system, site).get(environment) or {}
	if here.get("mode") not in MODES or not KEY.fullmatch(str(key)):
		return None
	given = _hash(session) if session else ""
	item = (here.get("sessions") or {}).get(given)
	# Another Umbraco user in the same browser has not come from Harbor
	if item and item["key"] == key and _live(item, now):
		if now - item["used"] > 60:
			with _changing(system, site) as found:
				kept = ((found.get(environment) or {}).get("sessions") or {}).get(given)
				if kept:
					kept["used"] = now
		return {"user": item["user"], "version": item["version"], "how": "session"}
	link = (here.get("links") or {}).get(key)
	if here["mode"] == "any" and link:
		return {"user": link["user"], "version": None, "how": "link"}
	return None


def close_session(system, site, environment, session):
	"""Logged out of the backoffice"""
	with _changing(system, site) as found:
		((found.get(environment) or {}).get("sessions") or {}).pop(_hash(session), None)


def links(system, site, environment):
	"""The linked Umbraco users: [{key, user, name, at}], the newest first"""
	found = (_read(system, site).get(environment) or {}).get("links") or {}
	return sorted(({"key": key, **item} for key, item in found.items()), key=lambda item: -item["at"])


def unlink(system, site, environment, key):
	"""An Umbraco user no longer linked: closed at once, their sessions too. Whether they were"""
	with _changing(system, site) as found:
		here = found.get(environment) or {}
		gone = (here.get("links") or {}).pop(key, None)
		if here.get("sessions"):
			here["sessions"] = {each: item for each, item in here["sessions"].items() if item["key"] != key}
	return gone is not None
