"""The packages with Auto update (Settings, Packages) kept up to date in the sites' projects: each night the newest version
that fits each site is looked for, on this server for a package that is here and on nuget.org for any other, and put in
the project of the sites that have the package already. One of Harbor's own jobs, on every server, with nothing to do
until a package has it.

Only the version in the project file is changed, as text: nothing is built, published or restarted, so what runs stays as
it is until the site is published. Never to a new major version, which can need changes of the site, nor in a locked site.

  /etc/cron.d/vns-auto-packages          the job
  /var/lib/harbor/auto-packages.json     how its last run ended, and the sites that wait for a publish with a new version
"""
import json
import os
from pathlib import Path
import time

from harbor.core.paths import BIN
from harbor.core.system import Stop
from harbor.sites.follow_package import helper
from harbor.sites.permissions_auto import own_minute, read_json

CRON = Path("/etc/cron.d/vns-auto-packages")
# lib/local_packages.py has it too, for the admin
STATE = Path("/var/lib/harbor/auto-packages.json")
LOG = Path("/var/log/harbor-auto-packages.log")
# After the nightly Fix permissions
HOUR = 4


def install(system):
	"""The job in place, at this server's own minute; run again by every update, so it runs the release in use"""
	cron = system.path(CRON)
	cron.parent.mkdir(parents=True, exist_ok=True)
	cron.write_text("SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
	                f"{own_minute()} {HOUR} * * * root /usr/bin/python3 {BIN} server auto-packages run >> {LOG} 2>&1\n", encoding="utf-8")
	os.chmod(cron, 0o644)
	system.say(f"Each night at {HOUR:02d}:{own_minute():02d} (server time) the packages with Auto update are looked for in their newest version.")


def status(system):
	"""{on, at, last, waiting}"""
	state = read_state(system)
	return {"on": system.path(CRON).is_file(), "at": f"{HOUR:02d}:{own_minute():02d}", "last": state.get("last"), "waiting": state["waiting"]}


def read_state(system):
	state = read_json(system.path(STATE), {})
	state = state if isinstance(state, dict) else {}
	return {**state, "waiting": [item for item in state.get("waiting") or [] if isinstance(item, dict)]}


def write_state(system, values):
	path = system.path(STATE)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.new")
	temporary.write_text(json.dumps({**read_state(system), **values}, indent="\t") + "\n", encoding="utf-8")
	os.replace(temporary, path)


def waiting(system, changed):
	"""What was changed in the sites' projects, kept until each is published (the admin sees when, by what it runs):
	one line for each site and package, from the version it had first"""
	kept = {(item.get("site"), item.get("package")): item for item in read_state(system)["waiting"]
	        if system.path(f"/var/www/{item.get('site')}").is_dir()}
	for item in changed:
		key = (item["site"], item["package"])
		earlier = kept.get(key)
		# Changed again before it was published: what it runs is still the first
		first = earlier["from"] if earlier and earlier.get("to") == item["from"] else item["from"]
		kept[key] = {**item, "from": first, "at": int(time.time())}
	write_state(system, {"waiting": sorted(kept.values(), key=lambda item: (item["site"], item["package"]))})


def _projects(system):
	"""Each site with one project of its own: (its folder, the project)"""
	root = system.path("/var/www")
	for path in sorted(root.iterdir() if root.is_dir() else []):
		projects = sorted(path.glob("*.csproj")) if path.is_dir() and not path.is_symlink() else []
		if len(projects) == 1 and not projects[0].is_symlink():
			yield path, projects[0]


def _locked(system, site):
	packages = helper("local_packages")
	return packages.locked(site, system.path(packages.SITES))


def lacking(system, package):
	"""(the sites without the package that a version of it fits, one that needs Umbraco only Umbraco sites: [{site, project, latest, locked}], what could not
	be looked up: [{site, package, error}])"""
	packages, online = helper("local_packages"), helper("online_packages")
	feed = system.path(packages.FEED)
	entry = packages.chosen(system.path(packages.SETTINGS)).get(package.lower()) or {"online": False}
	found, failed = [], []
	for path, project in _projects(system):
		umbraco, framework = packages.project_needs(project)
		if packages.references(project, package):
			continue
		try:
			latest = online.version_for(package, umbraco, framework, online=entry["online"] and not packages.is_umbraco(package), folder=feed)
		except online.ERRORS as error:
			failed.append({"site": path.name, "package": package, "error": f"nuget.org could not be asked: {error}"})
			continue
		if latest:
			found.append({"site": path.name, "project": str(project), "latest": latest, "locked": _locked(system, path.name)})
	return found, failed


def missing(system):
	"""The Umbraco sites that lack Harbor's own package, which every one is to have, as behind() has them: from nothing"""
	packages = helper("local_packages")
	found = ((path, project, packages.missing(project, system.path(packages.FEED))) for path, project in _projects(system))
	return [{"site": path.name, "project": str(project), "package": packages.HARBOR_PACKAGE, "current": "", "latest": latest, "locked": _locked(system, path.name)}
	        for path, project, latest in found if latest]


def add(system, package, sites):
	"""The package put in the projects of the sites chosen, each at the newest version that fits it. They wait for a publish"""
	projects = helper("csproj_packages")
	found, failed = lacking(system, package)
	wanted = [item for item in found if item["site"] in sites and not item["locked"]]
	system.plan([f"{item['site']}: {package} {item['latest']}" for item in wanted] or ["Look at the sites"])
	if not wanted:
		system.step("Look at the sites")
	changed = []
	left = [site for site in sites if site not in {item["site"] for item in wanted}]
	for item in wanted:
		system.step(f"{item['site']}: {package} {item['latest']}")
		try:
			projects.set_package(item["project"], package, item["latest"])
			changed.append({"site": item["site"], "package": package, "from": "", "to": item["latest"]})
			system.say(f"{package} {item['latest']} is in its project: publish {item['site']} and its environments to use it.")
		except (OSError, ValueError) as error:
			left.append(item["site"])
			system.warn(f"{item['site']} was not changed: {error}")
	waiting(system, changed)
	if left:
		raise Stop(f"Not added to {', '.join(left)}: locked, has it already, no version of it fits, or nuget.org did not answer.")
	return 0


def remove(system, package, sites):
	"""The package taken out of the projects of the sites chosen. They run as they are until they are published"""
	packages, projects = helper("local_packages"), helper("csproj_packages")
	if package.lower() == packages.HARBOR_PACKAGE.lower():
		raise Stop(f"{packages.HARBOR_PACKAGE} is a part of Harbor, and stays in the sites.")
	having = {path.name: (path, project) for path, project in _projects(system) if packages.references(project, package)}
	wanted = [site for site in sites if site in having and not _locked(system, site)]
	system.plan([f"{site}: without {package}" for site in wanted] or ["Look at the sites"])
	if not wanted:
		system.step("Look at the sites")
	changed, left = [], [site for site in sites if site not in wanted]
	for site in wanted:
		system.step(f"{site}: without {package}")
		path, project = having[site]
		current = dict(packages.named_by(path)).get(package.lower(), "")
		try:
			projects.remove_package(project, package)
			changed.append({"site": site, "package": package, "from": current, "to": ""})
			system.say(f"{package} {current} is out of its project: publish {site} and its environments to run without it.")
		except (OSError, ValueError) as error:
			left.append(site)
			system.warn(f"{site} was not changed: {error}")
	waiting(system, changed)
	if left:
		raise Stop(f"Not removed from {', '.join(left)}: locked, or it is not in its project.")
	return 0


def behind(system, package=""):
	"""(the sites a newer version fits: [{site, project, package, current, latest, locked}], what could not be looked up:
	[{site, package, error}]), of the packages with Auto update and Harbor's own, or of one package whether it has it or not"""
	packages, online = helper("local_packages"), helper("online_packages")
	feed = system.path(packages.FEED)
	wanted = [entry for entry in packages.chosen(system.path(packages.SETTINGS)).values()
	          if (entry["name"].lower() == package.lower() if package else entry["auto"]) and entry["name"] != packages.HARBOR_PACKAGE and not packages.is_umbraco(entry["name"])]
	# A part of Harbor, so always kept up to date, and only with the one that came with it
	wanted += [{"name": packages.HARBOR_PACKAGE, "online": False}] if not package else []
	found, failed = [], []
	for path, project in _projects(system) if wanted else []:
		named = dict(packages.named_by(path))
		umbraco, framework = packages.project_needs(project)
		for entry in wanted:
			current = named.get(entry["name"].lower(), "")
			# Not there, or no exact version (1.*): nothing to bring up to date
			if not packages.VERSION.fullmatch(current) or "*" in current or not packages.references(project, entry["name"]):
				continue
			try:
				latest = online.version_for(entry["name"], umbraco, framework, packages.version_key(current)[0][0], entry["online"], feed)
			except online.ERRORS as error:
				failed.append({"site": path.name, "package": entry["name"], "error": f"nuget.org could not be asked: {error}"})
				continue
			if not latest or packages.version_key(latest) <= packages.version_key(current):
				continue
			found.append({"site": path.name, "project": str(project), "package": entry["name"], "current": current, "latest": latest, "locked": _locked(system, path.name)})
	return found, failed


def held_back(system, package):
	"""The sites up to date with one of nuget.org's packages though it has a newer version, and why they do not get it:
	[{site, newest, why, umbraco, framework}] (lib/online_packages.py)"""
	packages, online = helper("local_packages"), helper("online_packages")
	entry = packages.chosen(system.path(packages.SETTINGS)).get(package.lower())
	if not entry or not entry["online"] or packages.has(package, system.path(packages.FEED)):
		return []
	older, failed = behind(system, package)
	left_out = {item["site"] for item in [*older, *failed]}
	found = []
	for path, project in _projects(system):
		current = dict(packages.named_by(path)).get(package.lower(), "")
		if path.name in left_out or not packages.VERSION.fullmatch(current) or "*" in current or not packages.references(project, package):
			continue
		umbraco, framework = packages.project_needs(project)
		try:
			held = online.held_back(entry["name"], current, umbraco, framework)
		except online.ERRORS:
			continue
		if held:
			found.append({"site": path.name, **held, "umbraco": umbraco, "framework": framework})
	return found


def run(system, dry_run=False, package=""):
	"""Its nightly run; with a package that one alone, as Update … sites… on it does, also without Auto update"""
	projects = helper("csproj_packages")
	found, failed = behind(system, package)
	found += missing(system) if not package else []
	locked = sorted({item["site"] for item in found if item["locked"]})
	found = [item for item in found if not item["locked"]]
	system.plan([f"{item['site']}: {item['package']} {item['latest']}" for item in found] or ["Look for new versions"])
	if not found:
		system.step("Look for new versions")
		system.say((f"No site has an older {package} than the newest that fits it." if package else "No site has a package with Auto update that has a new version for it.") if not failed else "No new version was found.")
	changed = []
	for item in found:
		system.step(f"{item['site']}: {item['package']} {item['latest']}")
		if dry_run:
			system.say(f"{item['site']} would get {item['package']} {item['latest']}" + (f" in place of {item['current']}." if item["current"] else "."))
			continue
		try:
			projects.set_package(item["project"], item["package"], item["latest"])
			changed.append({"site": item["site"], "package": item["package"], "from": item["current"], "to": item["latest"]})
			system.say((f"{item['current']} is now {item['latest']}" if item["current"] else f"{item['package']} {item['latest']} is put") + f" in its project: publish {item['site']} and its environments to use it.")
		except (OSError, ValueError) as error:
			failed.append({"site": item["site"], "package": item["package"], "error": str(error)[:300]})
	for item in failed:
		system.warn(f"{item['site']}, {item['package']}: {item['error']}")
	if locked:
		system.say(f"Locked, so left as they are: {', '.join(locked)}.")
	if dry_run:
		return 0
	waiting(system, changed)
	if not package:
		write_state(system, {"last": {"at": int(time.time()), "changed": changed, "failed": failed, "locked": locked}})
	if failed:
		raise Stop(f"{len(failed)} could not be brought up to date.")
	return 0
