"""A site's last day (Expiry… on its page): for a customer who has cancelled, but has paid until then. From the day after
it, what was chosen with the date:

  page     visitors of the site and its environments get the page that says it has expired (410 Gone), by a few lines in
           their Apache configs, as Blocking's are (harbor/sites/gate.py). Nothing is deleted or stopped: with the date
           moved or taken away the site is back. On Windows the same page as app_offline.htm in the IIS site's folder,
           which IIS shows in place of a .NET app (not of a site of HTML files alone); put back after a publish
  delete   the site is deleted with its environments, as Delete everything does, and the certificates and databases
           chosen with it. What cannot be deleted then (its server does not answer) shows the page meanwhile, and is
           tried again
  stop     its service, and its environments', is stopped, without that page: visitors get what a stopped site shows
  remind   nothing is changed: the site stays up, and it is only mailed. Stop and delete are not done on Windows

With each a note to oneself (send the customer their data), in the mails and under Needs attention, never shown to
visitors.

One environment can have a last day of its own (ENV below), whatever the site has: the page on it alone, or it alone
deleted. A lock does not hold a last day back: once it has one, what the date does is done on a locked site, or
environment, too. A new one is not set while it is locked. Those of Site expiry (Settings, Notifications) are mailed:

  deleted, or stopped                  some days before (SOON, unless set there; 0: not) and the day before its last
                                       day, with the note, then a report of what was done
  the page alone, or remind            on its last day, with the note
  whatever it is                       when something could not be done

  /etc/cron.d/vns-expiry                      the job, every hour
  /var/lib/harbor/sites/<site>/expiry.json    the last day and what then, never a password; an environment's own is
                                              expiry.<its id>.json beside it
  /var/lib/harbor/windows-expiry/<server>/<folder>.json    that of a Windows server's listed site, whose name here is
                                              windows:<server>/<folder>
  /var/lib/harbor/expiry-stopped/<service>    a service stopped with its last day (enabled, when it was): started again with the date moved or gone
  /etc/harbor/expiry-alerts.json              who is mailed, and how many days before

  harbor site expiry SITE [--env ENV] --last-day 2027-01-14 --then page|stop|delete|remind [--note TEXT]
  harbor site expiry SITE [--env ENV] --off               the date taken away, and the page with it
  harbor site expired-page UNIT [--stop | --off]   the page of one site's Apache config on this server
  harbor server expiry run [--dry-run]        what the job does
"""
from contextlib import contextmanager
from datetime import date, timedelta
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import time

from harbor.core.names import normalize_site_name, service_name
from harbor.core.paths import BIN, LIB
from harbor.core.system import CommandFailed, Stop
from harbor.sites.follow_package import helper
from harbor.sites.permissions_auto import own_minute, read_json

CRON = Path("/etc/cron.d/vns-expiry")
LOG = Path("/var/log/harbor-expiry.log")
LOCK = Path("/run/lock/harbor-expiry.lock")
SITES = "/var/lib/harbor/sites"
FILE = "expiry.json"
DELETED = "/var/lib/harbor/expired-sites.json"
ALERTS = "/etc/harbor/expiry-alerts.json"
MAILED = "/var/lib/harbor/expiry-mail.json"
PAGE = "/var/lib/vns/offline/expired.html"
THEN = ("page", "stop", "delete", "remind")
WINDOWS = "windows:"
WINDOWS_KEPT = "/var/lib/harbor/windows-expiry"
STOPPED = "/var/lib/harbor/expiry-stopped"
NOTE_MAX = 500
# What expired-page --stop says last on another server when the service there is stopped
RESTS = "stopped"
SOON = 14
START = "# Harbor: this site has expired (Expiry on its page)"
END = "# Harbor: end of this site has expired"
BLOCK = re.compile(r"(?m)^[ \t]*" + re.escape(START) + r"\n.*?^[ \t]*" + re.escape(END) + r"\n", re.S)
# Let's Encrypt's checks go through, so the certificate holds and the page is seen over HTTPS
LINES = (START, "RewriteEngine On", r"RewriteCond %{REQUEST_URI} !^/\.well-known/acme-challenge/", "RewriteCond %{REQUEST_URI} !^/vns-offline/",
         "RewriteRule ^ - [G]", "ErrorDocument 410 /vns-offline/expired.html", END)


# ---- the page, in one site's Apache config on this server
def with_page(text):
	"""The site's config with the lines in each of its hosts, once, before anything that sends a visitor on"""
	block = "".join(f"  {line}\n" for line in LINES)
	return re.sub(r"(?m)^([ \t]*ServerName[ \t].*\n)", lambda match: match.group(1) + block, without_page(text))


def without_page(text):
	return BLOCK.sub("", text)


def install_page(system):
	target = system.path(PAGE)
	target.parent.mkdir(parents=True, exist_ok=True)
	target.write_text((LIB / "site_expired.htm").read_text(encoding="utf-8"), encoding="utf-8")
	target.chmod(0o644)


def page(system, unit, on=True, stop=False):
	"""The page shown for a site or an environment on this server, or not any more; a config Apache refuses is taken
	back. With stop its service is stopped instead, without the page, and started again when it is off"""
	try:
		unit = normalize_site_name(unit)
	except ValueError:
		raise Stop(f"Not a site's name: {unit}") from None
	config = system.path(f"/etc/apache2/sites-available/{unit}.conf")
	if not config.is_file():
		raise Stop(f"{unit} has no Apache config here.")
	shows = on and not stop
	if shows:
		install_page(system)
	if not (on and stop):
		wake(system, unit)
	with system.apache_change():
		before = config.read_text()
		text = with_page(before) if shows else without_page(before)
		if text != before:
			if shows:
				if not BLOCK.search(text):
					raise Stop(f"{unit} has no ServerName in its Apache config, so the page cannot be shown.")
				system.run("a2enmod", "-q", "rewrite", capture=True)
			config.write_text(text)
			if not system.run("apache2ctl", "configtest", check=False, capture=True).ok:
				config.write_text(before)
				raise Stop("Apache refused the change, so it is taken back.")
			if system.run("systemctl", "is-active", "--quiet", "apache2", check=False).ok:
				system.run("systemctl", "reload", "apache2")
			system.say(f"{unit}: visitors {'see that it has expired' if shows else 'no longer see that it has expired'}.")
	return bool(on and stop) and rest(system, unit)


def rest(system, unit):
	"""The site's service stopped, also after a restart of the server. One stopped by hand is left so, and not started
	later either; one without a service (static files) has nothing to stop. Whether it rests now"""
	service = service_name(unit)
	mark = system.path(f"{STOPPED}/{service}")
	if not system.path(f"/etc/systemd/system/{service}.service").is_file() or not system.run("systemctl", "is-active", "--quiet", service, check=False).ok:
		return mark.is_file()
	if not mark.is_file():
		mark.parent.mkdir(parents=True, exist_ok=True)
		mark.write_text("enabled\n" if system.run("systemctl", "is-enabled", "--quiet", service, check=False).ok else "\n")
	system.run("systemctl", "disable", service, check=False, capture=True)
	system.run("systemctl", "stop", service)
	system.say(f"{unit}: its service is stopped.")
	return True


def wake(system, unit):
	"""The service rest stopped, started again as it was"""
	service = service_name(unit)
	mark = system.path(f"{STOPPED}/{service}")
	if not mark.is_file():
		return
	if mark.read_text().strip() == "enabled":
		system.run("systemctl", "enable", service, check=False, capture=True)
	mark.unlink()
	if system.run("systemctl", "start", service, check=False).ok:
		system.say(f"{unit}: its service is started.")
	else:
		system.warn(f"{unit}: its service could not be started: see its log.")


# ---- what is kept
def path_of(system, name, env=""):
	if name.startswith(WINDOWS):
		return system.path(f"{WINDOWS_KEPT}/{name[len(WINDOWS):]}.json")
	return system.path(f"{SITES}/{name}/" + (f"expiry.{env}.json" if env else FILE))


def kept(system, name):
	"""[env]: which of the site's have a last day, "" for the site itself first"""
	folder = system.path(f"{SITES}/{name}")
	return [*([""] if (folder / FILE).is_file() else []), *sorted(path.name[len("expiry."):-len(".json")] for path in folder.glob("expiry.*.json"))]


def read(system, name, env=""):
	"""The site's, or None when it has none (or one that cannot be read: nothing is ever deleted by a guess)"""
	entry = read_json(path_of(system, name, env), None)
	if not isinstance(entry, dict) or entry.get("then") not in THEN:
		return None
	try:
		date.fromisoformat(str(entry.get("last_day")))
	except ValueError:
		return None
	return entry


def write(system, name, entry, env=""):
	path = path_of(system, name, env)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.new")
	temporary.write_text(json.dumps(entry, indent="\t") + "\n", encoding="utf-8")
	os.chmod(temporary, 0o644)
	os.replace(temporary, path)


def restored(system, name):
	"""A site put back after a deletion: never deleted again by the date it had then"""
	for env in kept(system, name):
		entry = read(system, name, env)
		if entry and entry["then"] == "delete":
			write(system, name, {**entry, "then": "page"}, env)


def locked(system, name, env=""):
	"""Whether the site, or an environment of it alone, is locked: Harbor changes nothing of it. Of an environment with a
	last day of its own: the site, or that one"""
	folder = system.path(f"{SITES}/{name}")
	if env:
		return os.path.lexists(folder / "locked.json") or os.path.lexists(folder / f"locked.{env}.json")
	return any(folder.glob("locked.json")) or any(folder.glob("locked.*.json"))


@contextmanager
def alone(system):
	"""One at a time: the job, and a date set on a site's page"""
	path = system.path(LOCK)
	path.parent.mkdir(parents=True, exist_ok=True)
	with path.open("w") as handle:
		fcntl.flock(handle, fcntl.LOCK_EX)
		yield


# ---- the site and its environments, wherever they run
def places(system, name):
	"""[(key, unit, where)]: where is "" here, windows, or the environment's settings on another server"""
	from harbor.environments import settings
	root = f"/var/www/{name}"
	found = [("main", name, "")] if system.path(f"/etc/apache2/sites-available/{name}.conf").is_file() else []
	for target in settings.target_ids(system, root):
		values = settings.values(system, root, target) or {}
		if values.get("TARGET") == "windows":
			found.append((target, values.get("FOLDER", ""), "windows"))
		elif values.get("LOCAL_PATH"):
			found.append((target, values.get("FOLDER", ""), ""))
		else:
			found.append((target, values.get("FOLDER", ""), settings.load(system, root, target)))
	return found


def windows_share(system, name, key=""):
	"""The IIS site's folder, logged in: a Windows server's listed site, or an environment of a site here"""
	if name.startswith(WINDOWS):
		from harbor.server import windows_sites
		server, _, folder = name[len(WINDOWS):].partition("/")
		return windows_sites.open_share(system, server, folder)
	from harbor.environments import settings
	from harbor.environments.windows import Share
	try:
		return Share(system, settings.load(system, f"/var/www/{name}", key)).connect()
	except RuntimeError as error:
		raise Stop(str(error)) from None


def windows_page(system, name, on, key=""):
	"""The page as app_offline.htm in the IIS site's folder, which IIS shows in place of a .NET app; or Harbor's taken
	away again. A stop is never done on Windows"""
	try:
		windows_share(system, name, key).expired_page((LIB / "site_expired.htm").read_text(encoding="utf-8") if on else "")
	except RuntimeError as error:
		raise Stop(str(error)) from None


def pages(system, name, on, env="", stop=False, done=None):
	"""The page on the site and each of its environments (or env alone), or off them: what could not be changed, in
	words. An environment past a last day of its own is left as that says; taken off one of those, it stays by the site's.
	With stop they are stopped instead, without the page. done: each that was done is added to it, for the report"""
	from harbor.sites import convert
	problems = []
	done = [] if done is None else done
	shows = lambda other: bool((read(system, name, other) or {}).get("shown"))
	if name.startswith(WINDOWS):
		try:
			windows_page(system, name, on and not stop)
			done.append(f"{name[len(WINDOWS):]}: " + ("visitors see the message" if on and not stop else "the message is taken away"))
		except (Stop, CommandFailed, OSError) as error:
			problems.append(f"{name[len(WINDOWS):]}: {error}")
		return problems
	for key, unit, where in places(system, name):
		if (env and key != env) or (not on and env and shows("")) or (not env and key != "main" and shows(key)):
			continue
		try:
			if where == "":
				rests = page(system, unit, on, stop)
			elif where == "windows":
				# IIS shows app_offline.htm in place of the app; a stop is not done there: said in the dialog
				if stop:
					done.append(f"{unit or key}: on Windows, not stopped")
					continue
				windows_page(system, name, on, key)
				done.append(f"{unit or key}: " + ("visitors see the message" if on else "the message is taken away"))
				continue
			else:
				result = convert._remote_run(system, where, ("site", "expired-page", unit, *(["--off"] if not on else ["--stop"] if stop else [])), progress=False, capture=True)
				if not result.ok:
					said = [line for line in (result.stderr + result.stdout).splitlines() if line.strip() and not line.startswith("Warning: Permanently added")]
					raise Stop(said[-1] if said else "its server did not answer")
				rests = RESTS in result.stdout.splitlines()
			done.append(f"{unit}: " + ("visitors see the message" if not stop else "its service is stopped" if rests else "it had no service running to stop"))
		except (Stop, CommandFailed, OSError) as error:
			problems.append(f"{unit or key}{'' if where == '' else f' on {where.IP}'}: {error}")
	return problems


# ---- set on the site's page
def save(system, name, last_day, then, certificates=False, databases=None, by="", env="", note=""):
	"""databases: [{engine, database, connection (its id in the admin), host}], those chosen in the dialog. On a locked
	site, or environment, a last day it has works as on any other; a new one is not set while it is locked"""
	name = checked(system, name, env, locked_too=True)
	try:
		day = date.fromisoformat(last_day)
	except (TypeError, ValueError):
		raise Stop("The last day is a date, such as 2027-01-14.") from None
	if then not in THEN:
		raise Stop("Then is page, stop, delete or remind.")
	if then in ("stop", "delete") and on_windows(system, name, env):
		raise Stop("On Windows a site is not stopped or deleted by its last day: it shows a message (page), or you are reminded of it (remind).")
	note = "\n".join(line.rstrip() for line in note.strip().splitlines())
	if len(note) > NOTE_MAX:
		raise Stop(f"The note is at most {NOTE_MAX} characters.")
	today = date.today()
	left = (day - today).days
	with alone(system):
		before = read(system, name, env) or {}
		# Locked: a last day it has is changed, a new one is not set
		if not before and locked(system, name, env):
			raise Stop(f"{name}{' · ' + env if env else ''} is locked: its last day is set once it is unlocked.")
		# A year typed wrong must not take a site down within the hour: yesterday alone is now (Now in the dialog), done at
		# once. One past already stays while something else is changed, but never for a deletion
		if day < today and (then == "delete" or (before.get("last_day") != day.isoformat() and day != today - timedelta(days=1))):
			raise Stop("That day has passed: " + ("a site to be deleted at once is deleted with Delete." if then == "delete" else "its last day is today or later."))
		entry = {"last_day": day.isoformat(), "then": then, "certificates": bool(certificates and then == "delete"),
		         "databases": list(databases or []) if then == "delete" else [], "by": by, "at": int(time.time()), "shown": bool(before.get("shown")),
		         **({"note": note} if note else {}),
		         # Whoever sets it now knows it: only what comes later is mailed
		         "told": [*(["soon"] if 0 < alerts(system)["days"] >= left else []), *(["tomorrow"] if left <= 1 else []), *(["today"] if left <= 0 else []), *(["expired"] if left < 0 else [])]}
		write(system, name, entry, env)
		settle_page(system, name, entry, day < today and then in ("page", "stop"), env)
	return entry


def clear(system, name, env=""):
	name = checked(system, name, env, locked_too=True)
	with alone(system):
		entry = read(system, name, env)
		if entry and entry.get("shown"):
			settle_page(system, name, entry, False, env)
			if entry.get("error"):
				raise Stop(f"The date is kept, as the page could not be taken away everywhere: {entry['error']}")
		path_of(system, name, env).unlink(missing_ok=True)


def environment_ids(system, name):
	from harbor.environments import settings
	return settings.target_ids(system, f"/var/www/{name}")


def on_windows(system, name, env=""):
	if name.startswith(WINDOWS):
		return True
	return bool(env) and any(key == env and where == "windows" for key, _, where in places(system, name))


def windows_refs(system):
	"""The Windows servers' listed sites with a last day, each by its name here"""
	root = system.path(WINDOWS_KEPT)
	return [f"{WINDOWS}{path.parent.name}/{path.name[:-len('.json')]}" for path in sorted(root.glob("*/*.json")) if not path.name.startswith(".")] if root.is_dir() else []


def checked(system, name, env="", locked_too=False):
	if name.startswith(WINDOWS):
		from harbor.server import windows_sites
		server, _, folder = name[len(WINDOWS):].partition("/")
		windows_sites.entry_of(system, server)
		if env:
			raise Stop("A Windows server's listed site has no environments.")
		return f"{WINDOWS}{server}/{windows_sites.folder_name(folder)}"
	try:
		name = normalize_site_name(name)
	except ValueError:
		raise Stop("Invalid site name.") from None
	if not system.path(f"/var/www/{name}").is_dir():
		raise Stop(f"There is no site {name} here.")
	if env and env not in environment_ids(system, name):
		raise Stop(f"{name} has no environment {env}.")
	# Its date works on a locked one too (save, clear, the job): the lock holds all else
	if not locked_too and locked(system, name, env):
		raise Stop(f"{name}{' · ' + env if env else ''} is locked: Harbor changes nothing of it until it is unlocked on its page.")
	from harbor.install import admin
	if name in admin.admin_sites(system):
		raise Stop("The admin site is Harbor itself: it does not expire.")
	return name


def settle_page(system, name, entry, on, env=""):
	"""The page as it is to be, and what went wrong kept with the date (Needs attention says it)"""
	if not on and not entry.get("shown"):
		return
	entry["done"] = []
	problems = pages(system, name, on, env, entry["then"] == "stop", entry["done"])
	entry["shown"] = on or bool(problems)
	entry.pop("error", None)
	if problems:
		entry["error"] = "; ".join(problems)
		system.warn(f"{name}: {entry['error']}")
	write(system, name, entry, env)


def acts(entry):
	"""Whether Harbor takes the site down itself, deleted or stopped: told of before it, and what was done after it"""
	return entry["then"] in ("delete", "stop")


# ---- the job
def install(system):
	"""The job in place, at this server's own minute of each hour; run again by every update"""
	cron = system.path(CRON)
	cron.parent.mkdir(parents=True, exist_ok=True)
	cron.write_text("SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
	                f"{own_minute()} * * * * root /usr/bin/python3 {BIN} server expiry run >> {LOG} 2>&1\n", encoding="utf-8")
	os.chmod(cron, 0o644)
	system.say("Each hour the sites with a last day are looked at (Expiry on a site's page).")


def run(system, dry_run=False, today=None):
	"""Every site with a last day. 1 when something of it could not be done"""
	today = today or date.today()
	root = system.path(SITES)
	failed = False
	for name in windows_refs(system):
		with alone(system):
			entry = read(system, name)
			if not entry:
				continue
			if dry_run:
				system.say(f"{name}: last day {entry['last_day']}, then {entry['then']}: " + ("nothing yet" if date.fromisoformat(entry["last_day"]) >= today else "now"))
			elif there(system, name):
				look(system, name, entry, today)
			else:
				path_of(system, name).unlink(missing_ok=True)
	for folder in sorted({path.parent for path in root.glob("*/expiry*.json")}) if root.is_dir() else []:
		name = folder.name
		# The site itself first: deleted, its environments are too
		for env in kept(system, name):
			label = f"{name} · {env}" if env else name
			with alone(system):
				entry = read(system, name, env)
				if not entry:
					continue
				if not there(system, name, env):
					# Deleted by hand: a new one of the same name does not take its date over
					if not dry_run:
						path_of(system, name, env).unlink(missing_ok=True)
					continue
				if dry_run:
					gone = date.fromisoformat(entry["last_day"]) < today
					system.say(f"{label}: last day {entry['last_day']}, then {entry['then']}: "
					           + ("nothing yet" if not gone else "now"))
					continue
				try:
					failed |= not look(system, name, entry, today, env)
				except (Stop, CommandFailed, OSError, ValueError) as error:
					# One site's trouble never holds the next one's
					failed = True
					system.warn(f"{label}: {error}")
	return 1 if failed else 0


def there(system, name, env=""):
	if name.startswith(WINDOWS):
		# Its server still known: whether its folder is there is not asked of the share each hour
		from harbor.server import servers
		return name[len(WINDOWS):].partition("/")[0] in servers.servers(system, "windows")
	return system.path(f"/var/www/{name}").is_dir() and (not env or env in environment_ids(system, name))


def look(system, name, entry, today, env=""):
	"""One site, or environment, now: whether all that was to be done is done"""
	left = (date.fromisoformat(entry["last_day"]) - today).days
	if left >= 0:
		if entry.get("shown"):
			settle_page(system, name, entry, False, env)
		if not acts(entry):
			if left == 0:
				tell(system, name, entry, "today", env=env)
		elif left <= 1:
			tell(system, name, entry, "tomorrow", also=("soon",), env=env)
		elif left <= alerts(system)["days"]:
			tell(system, name, entry, "soon", env=env)
		return not entry.get("error")
	if entry["then"] == "remind":
		late(system, name, entry, env)
		return True
	if entry["then"] in ("page", "stop"):
		# Each time: a config written anew since (new bindings, a certificate) has the lines put in again
		settle_page(system, name, entry, True, env)
		if entry.get("error"):
			tell(system, name, entry, "failed", env=env)
		elif acts(entry):
			tell(system, name, entry, "expired", env=env)
		else:
			late(system, name, entry, env)
		return not entry.get("error")
	# Said by its address, which is not known once it is gone
	label = shown_name(system, name, env)
	left_behind = []
	units = [(unit or key, where) for key, unit, where in places(system, name) if not env or key == env]
	warned, warn = [], system.warn
	system.warn = lambda message: (warned.append(str(message)), warn(message))
	try:
		left_behind = delete(system, name, entry, env)
	except (Stop, CommandFailed, OSError, ValueError) as error:
		why = f"It could not be deleted: {error or 'see ' + str(LOG)}"
		system.warn(f"{label}: {why}")
		if not there(system, name, env):
			return False
		settle_page(system, name, entry, True, env)
		entry["error"] = "; ".join([why, *([entry["error"]] if entry.get("error") else [])])
		write(system, name, entry, env)
		tell(system, name, entry, "failed", env=env)
		return False
	finally:
		system.warn = warn
	entry["done"] = deleted(entry, units, left_behind, warned)
	path_of(system, name, env).unlink(missing_ok=True)
	if not env:
		tell_admin(system, name)
	note(system, f"Deleted {label}: its last day was {entry['last_day']}" + (f". Kept: {', '.join(left_behind)}" if left_behind else ""))
	tell(system, name, entry, "deleted", keep=False, env=env, label=label)
	return True


def late(system, name, entry, env=""):
	"""The mail of its last day, where nothing was mailed then (the server was off, or the mail server did not answer)"""
	if "today" not in entry.get("told", []):
		tell(system, name, entry, "expired", also=("today",), env=env)


def deleted(entry, units, left_behind, warned):
	"""What a deletion did, for its report: [line]. What it warned of is said as it said it"""
	lines = [f"{unit}: " + ("removed from Harbor. Its site and files on the Windows server are yours to delete" if where == "windows" else "deleted") for unit, where in units]
	lines.append("Certificates: " + ("revoked and removed" if entry.get("certificates") else "kept"))
	for item in entry.get("databases") or []:
		database = item["database"]
		if any(kept.startswith(f"{database} (") for kept in left_behind):
			continue
		lines.append(f"The database {database}: " + ("not deleted" if any(message.startswith(f"{database} could not be deleted") for message in warned) else "deleted"))
	return [*lines, *(f"Kept: the database {kept}" for kept in left_behind), *(f"Went wrong: {message}" for message in warned)]


def delete(system, name, entry, env=""):
	"""The site and its environments, as Delete everything does, or the environment alone, as its Delete site does. The
	databases that were chosen but are kept, in words"""
	from harbor.sites.delete import delete_site
	databases, left_behind = chosen_databases(system, name, entry, env)
	os.environ["VNS_DELETE_DATABASES"] = json.dumps(databases)
	try:
		delete_site(system, name, "y" if entry.get("certificates") else "n", "prod" if env else "all", env, only_here=False)
	finally:
		os.environ.pop("VNS_DELETE_DATABASES", None)
	return left_behind


def chosen_databases(system, name, entry, env=""):
	"""The databases chosen with the date, with the admin's connection to each as it is now; one another site has come to
	use since, or whose connection is gone, is kept"""
	wanted = [item for item in entry.get("databases") or [] if isinstance(item, dict) and item.get("database")]
	if not wanted:
		return [], []
	from harbor.sites import convert
	sql = helper("sql_admin")
	connections = {}
	for path in sorted(system.path("/var/www").glob("*/app/sql-connections.json")):
		connections.update({item["id"]: item for item in sql.connections(path)})
	own = {unit for key, unit, _ in places(system, name) if not env or key == env} | (set() if env else {name})
	roots = system.path("/var/lib/vns-roots")
	others = [convert.describe(system, path.name) for path in (sorted(roots.iterdir()) if roots.is_dir() else []) if path.name not in own]
	found, left_behind = [], []
	for item in wanted:
		connection = connections.get(item.get("connection"))
		used = next((other["unit"] for other in others if other.get("engine") == item.get("engine")
		             and str(other.get("database") or "").lower() == item["database"].lower()), "")
		if used:
			left_behind.append(f"{item['database']} ({used} uses it too)")
		elif not connection:
			left_behind.append(f"{item['database']} (its connection is no longer in Harbor)")
		else:
			found.append({"engine": item["engine"], "database": item["database"], "connection": {**connection, "host": item.get("host") or connection["host"]}})
	return found, left_behind


# ---- who is told
def tell_admin(system, name):
	"""The admin forgets who made the site, as when it is deleted there (forget_expired_sites in admin/app.py)"""
	path = system.path(DELETED)
	names = read_json(path, [])
	temporary = path.with_name(f".{path.name}.new")
	temporary.write_text(json.dumps(sorted({*(names if isinstance(names, list) else []), name})) + "\n", encoding="utf-8")
	os.replace(temporary, path)


def note(system, message):
	"""A line in the admin's activity log, as what is done there has"""
	for path in system.path("/var/www").glob("*/app/audit.log"):
		try:
			with path.open("a", encoding="utf-8") as stream:
				stream.write(json.dumps({"time": int(time.time()), "user": "Harbor", "ip": "", "message": message}) + "\n")
		except OSError as error:
			system.warn(f"The activity log could not be written: {error}")


def shown_day(day):
	return date.fromisoformat(day).strftime("%d.%m.%Y")


def shown_name(system, name, env=""):
	"""A site by its name, an environment by its address, a Windows server's listed site by its binding where one is noted"""
	if name.startswith(WINDOWS):
		server, _, folder = name[len(WINDOWS):].partition("/")
		for path in sorted(system.path("/var/www").glob("*/app/windows-sites.json")):
			noted = (read_json(path, {}).get(server) or {}).get(folder) or {}
			if noted.get("binding"):
				return noted["binding"]
		return folder
	if not env:
		return name
	from harbor.environments import settings
	values = settings.values(system, f"/var/www/{name}", env) or {}
	return values.get("BINDING") or values.get("FOLDER") or f"{name} · {env}"


def words(name, entry, what, env=""):
	"""(tone, label, title, detail) of a mail"""
	last = shown_day(entry["last_day"])
	after = (date.fromisoformat(entry["last_day"]) + timedelta(days=1)).strftime("%d.%m.%Y")
	change = "Change it with Expiry… on the site."
	if what in ("today", "expired") and not acts(entry):
		then = "Harbor changes nothing of it: the rest is yours to do." if entry["then"] == "remind" else f"From {after} visitors see that it has expired. Nothing is deleted or stopped."
		return ("amber", "Last day", f"{name} has its last day today", f"{last}. {then} {change}") if what == "today" else (
			"amber", "Expired", f"The last day of {name} has passed", f"It was {last}. {then}")
	then = "it is stopped" if entry["then"] == "stop" else "it is deleted" if env else "it is deleted with its environments"
	does = "deleted" if entry["then"] == "delete" else "stopped"
	return {
		"soon": ("amber", "Expires soon", f"{name} is {does} on {after}", f"Its last day is {last}: from {after} {then}. {change}"),
		"tomorrow": ("red", f"{does.capitalize()} soon", f"{name} is {does} on {after}", f"Its last day is {last}: from {after} {then}. {change}"),
		"expired": ("blue", "Stopped", f"{name} is stopped", f"Its last day was {last}. " + "Nothing is deleted."),
		"deleted": ("blue", "Deleted", f"{name} is deleted", f"Its last day was {last}."),
		"failed": ("red", "Needs attention", f"{name} has expired, but not all was done", f"Its last day was {last}. {entry.get('error', '')}. Harbor tries again every hour."),
	}[what]


def alerts(system):
	"""Site expiry under Settings, Notifications: {enabled, emails, days before the last day}. On until it is turned off;
	without addresses of its own the mail server's default recipients are mailed"""
	try:
		return validate_alerts(read_json(system.path(ALERTS), {}))
	except ValueError:
		return validate_alerts({})


def validate_alerts(data):
	if not isinstance(data, dict) or set(data) - {"enabled", "emails", "days"}:
		raise ValueError("Site expiry has enabled, emails and days")
	enabled, days = data.get("enabled", True), data.get("days", SOON)
	if not isinstance(enabled, bool):
		raise ValueError("Site expiry is on or off")
	if isinstance(days, bool) or not isinstance(days, int) or (days and not 2 <= days <= 90):
		raise ValueError("The first mail is 2 to 90 days before the last day, or 0 for none")
	return {"enabled": enabled, "emails": helper("site_report").checked_emails(data.get("emails", [])), "days": days}


def save_alerts(system, data):
	settings = validate_alerts(data)
	path = system.path(ALERTS)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(settings, indent="\t") + "\n", encoding="utf-8")
	path.chmod(0o600)
	return settings


def mail_tried(system, error=""):
	"""The last mail that could not be sent, for its card; gone once one is"""
	path = system.path(MAILED)
	if error:
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps({"mail_error": {"at": int(time.time()), "error": error}}) + "\n", encoding="utf-8")
	else:
		path.unlink(missing_ok=True)


def test_mail(system, emails):
	"""The first mail of a made-up site, to the addresses given: {subject, body, to, error}"""
	report = helper("site_report")
	host = socket.gethostname()
	to = report.checked_emails(emails)
	entry = {"last_day": (date.today() + timedelta(days=alerts(system)["days"] or 1)).isoformat(), "then": "delete"}
	tone, says, title, detail = words("shop.example.com", entry, "soon")
	subject, lead = f"[{host}] TEST: {title}", "A test of Site expiry, with a made-up site: this is how the mails look."
	html = report.page(host, tone, "Test: " + title, lead, [report.section("Site", report.row(tone, says, report.link("shop.example.com"), detail))],
	                   f"Sent by Harbor on <strong>{report.esc(host)}</strong> as set under Settings, Notifications.", kind="Test: site expiry")
	error = ""
	try:
		report.send(report.load_mail(system.path(report.MAIL)), to, subject, f"{lead}\n\n{title}\n\n{detail}\n", html=html)
	except Exception as failed:  # noqa: BLE001 - smtplib, ssl and socket each have their own
		error = report.failure(failed)
	mail_tried(system, error)
	return {"subject": subject, "body": f"{lead}\n\n{title}\n\n{detail}\n", "to": [] if error else to, "error": f"Not sent: {error}" if error else ""}


def tell(system, name, entry, what, also=(), keep=True, env="", label=""):
	"""A mail to those of Site expiry under Notifications, once for each thing. One that could not be sent is tried again
	next time; while it is off, nothing is kept to be mailed later"""
	if what in entry.get("told", []):
		return
	report = helper("site_report")
	settings = report.load_mail(system.path(report.MAIL))
	chosen = alerts(system)
	to = report.recipients(chosen["emails"], settings)
	if chosen["enabled"] and settings.get("host") and to:
		host = socket.gethostname()
		site = label or shown_name(system, name, env)
		tone, says, title, detail = words(site, entry, what, env)
		# The note while there is something to do about it; what was done in the report of it
		reports = what in ("deleted", "failed") or what == "expired" and acts(entry)
		note = "" if reports else entry.get("note") or ""
		done = entry.get("done") or [] if reports else []
		where = f"Site on {name[len(WINDOWS):].partition('/')[0]}, Windows" if name.startswith(WINDOWS) else f"Environment of {name}" if env else "Site"
		sections = [report.section(where, report.row(tone, says, report.link(site) if "." in site else f'<span class="tx" style="color:#111827">{report.esc(site)}</span>', detail))]
		if done:
			wrong = any(line.startswith("Went wrong") or line.endswith(": not deleted") for line in done)
			sections.append(report.section("What was done", report.row("red" if wrong else "green", "Not all" if wrong else "Done",
			                f'<span class="tx2" style="font-size:14px;font-weight:400;color:#374151">{"<br>".join(report.esc(line) for line in done)}</span>')))
		if note:
			sections.append(report.section("Your note", report.row("blue", "Remember", f'<span class="tx" style="color:#111827">{report.esc(note)}</span>'.replace("\n", "<br>"))))
		html = report.page(host, tone, title, detail, sections,
		                   f"Sent by Harbor on <strong>{report.esc(host)}</strong> as set under Settings, Notifications.", kind="Expiry")
		try:
			report.send(settings, to, f"[{host}] {title}", f"{title}\n\n{detail}\n" + ("\nWhat was done:\n" + "".join(f"- {line}\n" for line in done) if done else "") + (f"\nYour note:\n{note}\n" if note else ""), html=html)
		except Exception as error:  # noqa: BLE001 - smtplib, ssl and socket each have their own
			system.warn(f"{name}: the mail could not be sent: {error}")
			mail_tried(system, report.failure(error))
			return
		mail_tried(system)
	if keep:
		entry["told"] = sorted({*entry.get("told", []), what, *also})
		write(system, name, entry, env)
