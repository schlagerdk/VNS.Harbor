"""What nuget.org has of a package, for Settings, Packages: the newest version of it that fits a site, for new Umbraco
sites (harbor/sites/create.py) and for those kept up to date by themselves (harbor/sites/auto_packages.py).

What fits is read from the package's own needs, not from its version number: the .NET it is built for, and the Umbraco it
asks for. Some name no Umbraco themselves but a package of their own family that does (uSync, uSync.BackOffice,
uSync.Core), so that is followed. A package that is on this server itself (lib/local_packages.py) is taken from here alone:
one by the same name on nuget.org may be somebody else's.
"""
from concurrent.futures import ThreadPoolExecutor
import http.client
import importlib.util
from pathlib import Path
import time
import urllib.error
import urllib.parse


def _beside(name):
	spec = importlib.util.spec_from_file_location(f"vns_online_{name}", Path(__file__).with_name(f"{name}.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


local = _beside("local_packages")
_nuget = _beside("publish_status")
version_key = local.version_key
# What a question to nuget.org can end with
ERRORS = (OSError, ValueError, KeyError, http.client.HTTPException)
# How long an answer is kept, in this process: one page asks for the same many times
KEPT_SECONDS = 600
KEPT_MOST = 200
DEPTH = 4
_kept = {}


def ask(url):
	now = time.monotonic()
	kept = _kept.get(url)
	if kept and now - kept[0] < KEPT_SECONDS:
		return kept[1]
	found = _nuget._nuget_json(url)
	if len(_kept) >= KEPT_MOST:
		_kept.clear()
	_kept[url] = (now, found)
	return found


def pages(name):
	"""The pages nuget.org lists a package's versions on, newest first"""
	return list(reversed(ask(_nuget.NUGET_REGISTRATION.format(urllib.parse.quote(name.lower()))).get("items") or []))


def on_page(page):
	"""The versions on a page, newest first, as lib/local_packages.py has a package: {name, version, listed, description, groups}"""
	items = page.get("items")
	if items is None:
		items = ask(page["@id"]).get("items") or []
	found = []
	for item in items:
		entry = item.get("catalogEntry") or {}
		if entry.get("version"):
			found.append({"name": str(entry.get("id") or ""), "version": str(entry["version"]), "listed": entry.get("listed") is not False,
			              "description": " ".join(str(entry.get("description") or "").split())[:300],
			              "groups": [{"framework": group.get("targetFramework") or "", "dependencies": {each["id"]: each.get("range") or "" for each in group.get("dependencies") or []}}
			                         for group in entry.get("dependencyGroups") or []]})
	return sorted(found, key=lambda each: version_key(each["version"]), reverse=True)


def stable(name):
	"""Its released versions, newest first, a page read only when it is come to"""
	for page in pages(name):
		yield from (each for each in on_page(page) if each["listed"] and "-" not in each["version"].split("+")[0])


def at_version(name, version):
	"""A package at one version, or None"""
	wanted = version_key(version)
	for page in pages(name):
		if page.get("lower") and page.get("upper") and not version_key(page["lower"]) <= wanted <= version_key(page["upper"]):
			continue
		for each in on_page(page):
			if version_key(each["version"]) == wanted:
				return each
	return None


def umbraco_needs(name, package, framework="", depth=DEPTH):
	"""The versions of Umbraco the package asks for, itself or through its own family: [range]"""
	group = local.group_for(package["groups"], framework)
	if not group:
		return []
	direct = [versions for each, versions in group["dependencies"].items() if local.is_umbraco(each)]
	if direct or not depth:
		return direct
	family = name.split(".")[0].lower() + "."
	for each, versions in group["dependencies"].items():
		# NuGet takes the lowest version a dependency allows
		lowest = versions.strip("[]() ").split(",")[0].strip()
		if each.lower().startswith(family) and lowest:
			found = at_version(each, lowest)
			needs = umbraco_needs(each, found, framework, depth - 1) if found else []
			if needs:
				return needs
	return []


def fits(name, package, umbraco="", framework=""):
	if package["groups"] and not local.group_for(package["groups"], framework):
		return False
	return all(umbraco and local.in_range(versions, umbraco) for versions in umbraco_needs(name, package, framework))


def newest(name, umbraco="", framework="", major=None):
	"""The newest released version on nuget.org that fits, or "". With major only within that major version"""
	for package in stable(name):
		mine = version_key(package["version"])[0][0]
		if major is not None and mine > major:
			continue
		if major is not None and mine < major:
			break
		if fits(name, package, umbraco, framework):
			return package["version"]
	return ""


def version_for(name, umbraco="", framework="", major=None, online=True, folder=local.FEED):
	"""The version a site gets: the newest here that fits when the package is here, else nuget.org's. "" for none"""
	if local.has(name, folder):
		return local.newest(name, umbraco, framework, folder, major)
	return newest(name, umbraco, framework, major) if online else ""


def held_back(name, current, umbraco="", framework=""):
	"""Why a site that has the newest version that fits within its major version is not on nuget.org's newest:
	{newest, why}, why being "major" (it fits, but a new major version is a choice), "umbraco" or "framework" (it is for a
	newer one than the site's). None when it is on the newest"""
	package = next(stable(name), None)
	if not package or version_key(package["version"]) <= version_key(current):
		return None
	fitting = newest(name, umbraco, framework)
	if fitting and version_key(fitting) > version_key(current):
		return {"newest": fitting, "why": "major"}
	needs = umbraco_needs(name, package)
	if umbraco and any(not local.in_range(versions, umbraco) for versions in needs):
		return {"newest": package["version"], "why": "umbraco"}
	return {"newest": package["version"], "why": "framework"}


def for_project(project, folder=local.FEED, settings=local.SETTINGS):
	"""Every package in Settings, Packages that the project lacks, with the version it gets: [{name, version}], "" when none
	fits and None when nuget.org could not be asked. Several are asked of at once"""
	umbraco, framework = local.project_needs(project)
	found = local.listed(project, folder, settings)

	def ask_for(item):
		try:
			return {**item, "version": newest(item["name"], umbraco, framework)}
		except ERRORS:
			return item

	with ThreadPoolExecutor(max_workers=8) as pool:
		return list(pool.map(lambda item: ask_for(item) if item["version"] is None else item, found))


def about(name):
	"""The newest of a package on nuget.org, to show: {name, version, description, umbraco, framework}. LookupError when
	nuget.org has none by the name"""
	try:
		package = next(stable(name), None)
	except urllib.error.HTTPError as error:
		if error.code != 404:
			raise
		package = None
	if not package:
		raise LookupError(f"nuget.org has no released package named {name}")
	needs = umbraco_needs(name, package)
	return {"name": package["name"] or name, "version": package["version"], "description": package["description"],
	        "umbraco": local.range_text(needs[0]) if needs else None,
	        # Only the .NET versions a site can be on: a library's old ones say nothing here
	        "framework": ", ".join(group["framework"] for group in package["groups"] if (_nuget._core_framework(group["framework"]) or (0,))[0] >= 8)}
