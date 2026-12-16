"""The NuGet packages kept on this server itself, a NuGet source of every user here (FEED): VNS.Harbor, which comes with
each release of Harbor and belongs to it (harbor/install/packages.py), and those uploaded in Settings, Packages. Which
packages new Umbraco sites get, and which are kept up to date, is here too, also of those that are nuget.org's
(lib/online_packages.py asks it for their versions).

Added without a version, a package that is here is the newest of it that fits the project's Umbraco and .NET. Check
offers Harbor's own from here alone, never a newer one on nuget.org, which would be for a newer Harbor; an uploaded one
at the newest of the two.
"""
import filecmp
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ElementTree
import zipfile

FEED = "/var/lib/harbor/nuget"
# The packages chosen:
# {"packages": {"uSync": {"online": true, "new_sites": true, "auto": false}}}
#   online     it is nuget.org's: its versions are asked for there, unless it is on this server
#   new_sites  every new Umbraco site it fits gets it
#   auto       the sites that have it get its new versions, each night (harbor/sites/auto_packages.py)
SETTINGS = "/var/lib/harbor/packages.json"
# The packages of the release in use
OWN = Path(__file__).resolve().parents[1] / "packages"
# What Auto update has changed in the sites' projects (harbor/sites/auto_packages.py)
STATE = "/var/lib/harbor/auto-packages.json"
HARBOR_PACKAGE = "VNS.Harbor"
# What every new Umbraco site gets until something else is chosen: the pages a new site starts with are built on them
STANDARD = ("VNS.Umbraco", "uSync")
# Umbraco itself: a new version of it is the user's to choose, on the site
UMBRACO = re.compile(r"umbraco\.(cms(?!\.integrations\b)|templates)(\.|$)", re.I)
# Harbor's state of each site: its locks
SITES = "/var/lib/harbor/sites"
NUSPEC_LIMIT = 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,127}")
# NuGet keeps each version it has restored: one deleted here is taken out of there too
CACHES = ("/var/lib/vns-build/.nuget/packages", "/root/.nuget/packages")

_spec = importlib.util.spec_from_file_location("vns_local_packages_versions", Path(__file__).with_name("publish_status.py"))
_versions = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_versions)
version_key = _versions.version_key
framework_supports = _versions.framework_supports

# What each file says, read once: path -> (modified, size, the package)
_read = {}


def read_package(path):
	"""A .nupkg's {name, version, file, groups: [{framework, dependencies: {name: versions}}]}, or None when it is none"""
	try:
		with zipfile.ZipFile(path) as archive:
			name = next(item for item in archive.namelist() if "/" not in item and item.lower().endswith(".nuspec"))
			if archive.getinfo(name).file_size > NUSPEC_LIMIT:
				return None
			data = archive.read(name)
		if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
			return None
		root = ElementTree.fromstring(data)
	except (OSError, StopIteration, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError):
		return None
	# The namespace differs with the NuGet version that packed it
	for element in root.iter():
		element.tag = element.tag.rsplit("}", 1)[-1]
	metadata = root.find("metadata")
	if metadata is None or not metadata.findtext("id") or not metadata.findtext("version"):
		return None

	def dependencies(parent):
		return {item.get("id", ""): item.get("version", "") for item in parent.findall("dependency")}

	listed = metadata.find("dependencies")
	groups = [] if listed is None else [{"framework": group.get("targetFramework", ""), "dependencies": dependencies(group)} for group in listed.findall("group")]
	if listed is not None and not groups and dependencies(listed):
		groups = [{"framework": "", "dependencies": dependencies(listed)}]
	return {"name": metadata.findtext("id").strip(), "version": metadata.findtext("version").strip(), "file": str(path), "groups": groups,
	        "description": " ".join((metadata.findtext("description") or "").split())[:300]}


def packages(folder=FEED):
	"""Every package in the folder"""
	found = []
	for path in sorted(Path(folder).glob("*.nupkg")):
		try:
			stat = path.stat()
		except OSError:
			continue
		kept = _read.get(str(path))
		if not kept or kept[:2] != (stat.st_mtime_ns, stat.st_size):
			kept = _read[str(path)] = (stat.st_mtime_ns, stat.st_size, read_package(path))
		if kept[2]:
			found.append(kept[2])
	return found


def has(name, folder=FEED):
	return any(item["name"].lower() == name.lower() for item in packages(folder))


def in_range(versions, version):
	"""Whether a version is in a dependency's versions as NuGet writes them: 1.0 (that or newer), [1.0, 2.0), (, 2.0], [1.0]"""
	versions = versions.strip()
	if not versions:
		return True
	if versions[0] not in "[(":
		return version_key(version) >= version_key(versions)
	low, comma, high = (part.strip() for part in versions[1:-1].partition(","))
	if not comma:
		return version_key(version) == version_key(low)
	mine = version_key(version)
	if low and (mine < version_key(low) or mine == version_key(low) and versions[0] == "("):
		return False
	return not (high and (mine > version_key(high) or mine == version_key(high) and versions[-1] == ")"))


def is_umbraco(name):
	return bool(UMBRACO.match(name))


def group_for(groups, framework=""):
	"""The dependencies a project on this .NET gets of a package built for several: those of the newest it can use.
	None when it can use none"""
	usable = [group for group in groups if not framework or framework_supports(group["framework"], framework)]
	return max(usable, key=lambda group: _versions._core_framework(group["framework"]) or (0, 0, ""), default=None)


def fits(package, umbraco="", framework=""):
	"""Whether a project on this Umbraco ("" for none) and .NET ("" when not known) can use the package"""
	group = group_for(package["groups"], framework)
	if package["groups"] and not group:
		return False
	needs = [versions for name, versions in group["dependencies"].items() if is_umbraco(name)] if group else []
	return all(umbraco and in_range(versions, umbraco) for versions in needs)


def newest(name, umbraco="", framework="", folder=FEED, major=None):
	"""The newest stable version here of a package that fits, or "". With major only within that major version"""
	versions = [item["version"] for item in packages(folder)
	            if item["name"].lower() == name.lower() and "-" not in item["version"].split("+")[0] and fits(item, umbraco, framework)
	            and (major is None or version_key(item["version"])[0][0] == major)]
	return max(versions, key=version_key, default="")


def project_needs(project):
	"""(its Umbraco version, its framework) of a .csproj, read as text; "" for what it does not say. The Umbraco version
	can be in Directory.Packages.props beside it or above it"""
	def read(path):
		try:
			return path.read_text(encoding="utf-8-sig", errors="replace")
		except OSError:
			return ""

	project = Path(project)
	text = read(project)
	framework = re.search(r"<TargetFrameworks?>\s*([^<;\s]+)", text, re.I)
	umbraco = ""
	element = re.search(r"<PackageReference\b[^>]*\bInclude\s*=\s*[\"']Umbraco\.Cms[\"'][^>]*?(?:/>|>.*?</PackageReference\s*>)", text, re.I | re.S)
	if element:
		texts = [element.group(0)]
		for folder in [project.parent, *project.parent.parents]:
			props = folder / "Directory.Packages.props"
			if props.is_file() and not props.is_symlink():
				central = re.search(r"<PackageVersion\b[^>]*\bInclude\s*=\s*[\"']Umbraco\.Cms[\"'][^>]*?(?:/>|>.*?</PackageVersion\s*>)", read(props), re.I | re.S)
				texts += [central.group(0)] if central else []
				break
		for item in texts:
			version = re.search(r"\bVersion\s*=\s*[\"']\s*[\[(]?\s*([0-9][0-9A-Za-z.+-]*)", item) or re.search(r"<Version\s*>\s*[\[(]?\s*([0-9][0-9A-Za-z.+-]*)", item, re.I)
			if version:
				umbraco = version.group(1)
				break
	return umbraco, framework.group(1).lower() if framework else ""


def listed(project, folder=FEED, settings=SETTINGS):
	"""Every package in Settings, Packages that the project lacks, for its Add package: [{name, version}], the version the
	newest here that fits, "" when none does, and None for one of nuget.org's, which is asked of by itself
	(online_packages.for_project)"""
	umbraco, framework = project_needs(project)
	here = {item["name"].lower(): item["name"] for item in packages(folder)}
	names = {**{key: entry["name"] for key, entry in chosen(settings).items() if entry["online"] and not is_umbraco(entry["name"])}, **here}
	return [{"name": name, "version": newest(name, umbraco, framework, folder) if key in here else None}
	        for key, name in sorted(names.items()) if not references(project, name)]


def named_by(site_root):
	"""The packages a site's projects name, as [(name in lower case, version)]"""
	named = set()
	for path in [*Path(site_root).glob("*.csproj"), Path(site_root) / "Directory.Packages.props"]:
		try:
			text = path.read_text(encoding="utf-8-sig", errors="replace")
		except OSError:
			continue
		for element in re.findall(r"<Package(?:Reference|Version)\b[^>]*>", text, re.I):
			name = re.search(r"\bInclude\s*=\s*[\"']([^\"']+)", element)
			version = re.search(r"\bVersion\s*=\s*[\"']([^\"']+)", element)
			if name and version:
				named.add((name.group(1).strip().lower(), version.group(1).strip()))
	return sorted(named)


def references(project, name):
	"""Whether the project itself asks for the package: a version in Directory.Packages.props alone does not"""
	try:
		text = Path(project).read_text(encoding="utf-8-sig", errors="replace")
	except OSError:
		return False
	return bool(re.search(rf"<PackageReference\b[^>]*\bInclude\s*=\s*[\"']\s*{re.escape(name)}\s*[\"']", text, re.I))


def missing(project, folder=FEED):
	"""The version of Harbor's own package that an Umbraco project is to have and lacks; "" when it has it, or none fits.
	A Directory.Build.props or Directory.Packages.props that gives it to every project has it too"""
	if not project_needs(project)[0] or references(project, HARBOR_PACKAGE):
		return ""
	for above in Path(project).parents:
		for name in ("Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props"):
			try:
				text = (above / name).read_text(encoding="utf-8-sig", errors="replace")
			except OSError:
				continue
			if re.search(rf"<(?:Global)?PackageReference\b[^>]*\bInclude\s*=\s*[\"']\s*{re.escape(HARBOR_PACKAGE)}\s*[\"']", text, re.I):
				return ""
	return newest(HARBOR_PACKAGE, *project_needs(project), folder)


def names(named, package):
	"""Whether what a site's projects name is this package at this version (a floating one, 1.*, can be any)"""
	return any(name == package["name"].lower() and ("*" in version or version_key(version) == version_key(package["version"])) for name, version in named)


def used_by(site_root, folder=FEED):
	"""The files here of the packages a site's projects name, at the versions they name: what it needs along when it goes
	to another server, whose Harbor may have another version of them"""
	named = named_by(site_root)
	return [item["file"] for item in packages(folder) if names(named, item) and os.path.isfile(item["file"])]


# ---- Settings, Packages: what is here, uploaded, deleted, given to every new Umbraco site, and kept up to date

def belongs(name, own=OWN):
	"""Whether a package is Harbor's own: the release in use brings it"""
	return has(name, own)


def read_settings(settings=SETTINGS):
	try:
		found = json.loads(Path(settings).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return found if isinstance(found, dict) else {}


def write_settings(values, settings=SETTINGS):
	path = Path(settings)
	temporary = path.with_name(f".{path.name}.new")
	temporary.write_text(json.dumps({**read_settings(settings), **values}, indent="\t") + "\n", encoding="utf-8")
	os.replace(temporary, path)


def chosen(settings=SETTINGS):
	"""The packages chosen: {name in lower case: {name, online, new_sites, auto}}. The standard ones until something is"""
	found = read_settings(settings).get("packages")
	if not isinstance(found, dict):
		return {name.lower(): {"name": name, "online": True, "new_sites": True, "auto": False} for name in STANDARD}
	return {name.lower(): {"name": name, **{key: values.get(key) is True for key in ("online", "new_sites", "auto")}}
	        for name, values in found.items() if NAME.fullmatch(name) and isinstance(values, dict)}


def _write_chosen(entries, settings):
	write_settings({"packages": {entry["name"]: {key: entry[key] for key in ("online", "new_sites", "auto")}
	                             for entry in sorted(entries.values(), key=lambda each: each["name"].lower())}}, settings)


def choose(name, settings=SETTINGS, folder=FEED, **values):
	"""What is chosen for a package: online, new_sites and auto, those given. It is one that is here, or nuget.org's"""
	entries = chosen(settings)
	here = next((item["name"] for item in packages(folder) if item["name"].lower() == name.lower()), None)
	entry = entries.get(name.lower()) or {"name": here or name, "online": False, "new_sites": False, "auto": False}
	entry.update({key: value is True for key, value in values.items() if key in ("online", "new_sites", "auto") and value is not None})
	if not here and not entry["online"]:
		raise ValueError(f"{name} is not on this server")
	entries[name.lower()] = entry
	_write_chosen(entries, settings)


def forget(name, settings=SETTINGS):
	"""A package no longer among the chosen: no new site gets it, and no site's is kept up to date"""
	entries = chosen(settings)
	if entries.pop(name.lower(), None):
		_write_chosen(entries, settings)


def for_new_sites(settings=SETTINGS):
	"""The packages every new Umbraco site gets: the standard ones first, as the others may build on them"""
	order = [name.lower() for name in STANDARD]
	return sorted((entry for entry in chosen(settings).values() if entry["new_sites"]),
	              key=lambda entry: (order.index(entry["name"].lower()) if entry["name"].lower() in order else len(order), entry["name"].lower()))


def add(path, folder=FEED):
	"""A package file put here under its own name: the package. A version that is here is never replaced by other
	contents, as NuGet keeps the first it has seen of it"""
	package = read_package(path)
	if not package or not NAME.fullmatch(package["name"]) or not VERSION.fullmatch(package["version"]):
		raise ValueError("Not a NuGet package (.nupkg)")
	target = Path(folder) / f'{package["name"]}.{package["version"]}.nupkg'
	there = next((Path(item["file"]) for item in packages(folder)
	              if item["name"].lower() == package["name"].lower() and version_key(item["version"]) == version_key(package["version"])), None)
	if there:
		if filecmp.cmp(path, there, shallow=False):
			return package
		raise ValueError(f'{package["name"]} {package["version"]} is here already with other contents: give the changed package a new version')
	Path(folder).mkdir(parents=True, exist_ok=True)
	# Whole or not at all: a build may read the folder now
	temporary = Path(folder) / f".{target.name}.new"
	shutil.copyfile(path, temporary)
	temporary.chmod(0o644)
	os.replace(temporary, target)
	return package


def find(name, version, folder=FEED):
	"""The package here of this name and version, or None"""
	return next((item for item in packages(folder) if item["name"].lower() == name.lower() and item["version"].lower() == version.lower()), None)


def sites_with(package, web_root):
	"""The sites whose projects name the package at its version"""
	root = Path(web_root)
	return sorted(path.name for path in (root.iterdir() if root.is_dir() else []) if path.is_dir() and not path.is_symlink() and names(named_by(path), package))


def remove(name, version, web_root, folder=FEED, own=OWN, settings=SETTINGS, caches=CACHES):
	"""A package version deleted here, also from what NuGet has kept of it: never one a site's project names, nor the
	one the release in use brings"""
	package = find(name, version, folder)
	if not package:
		raise LookupError(f"{name} {version} is not on this server")
	if find(name, version, own):
		raise ValueError(f"{name} {version} comes with this Harbor: it stays")
	sites = sites_with(package, web_root)
	if sites:
		raise ValueError(f"{name} {version} is used by {', '.join(sites)}")
	os.unlink(package["file"])
	for cache in caches:
		kept = Path(cache) / package["name"].lower()
		shutil.rmtree(kept / package["version"].lower(), ignore_errors=True)
		if kept.is_dir() and not any(kept.iterdir()):
			kept.rmdir()
	# The last of it: nothing is chosen for it any more, unless it is nuget.org's too
	if not has(name, folder) and not chosen(settings).get(name.lower(), {}).get("online"):
		forget(name, settings)


def locked(site, sites=SITES):
	"""Locked, all of it or its main site alone: Harbor changes nothing of it (the admin's site_lock and env_lock)"""
	return any(os.path.lexists(Path(sites) / site / file) for file in ("locked.json", "locked.main.json"))


def behind(web_root, sites=SITES, folder=FEED, name=HARBOR_PACKAGE):
	"""The sites here whose project has an older version of Harbor's own package than the newest here that fits it:
	[{site, project, current, latest, locked}]. Never one back to an older version, nor one that names no exact version"""
	root, found = Path(web_root), []
	for path in sorted(root.iterdir() if root.is_dir() else []):
		projects = sorted(path.glob("*.csproj")) if path.is_dir() and not path.is_symlink() else []
		if len(projects) != 1 or projects[0].is_symlink():
			continue
		current = next((version for named, version in named_by(path) if named == name.lower()), "") if references(projects[0], name) else ""
		latest = newest(name, *project_needs(projects[0]), folder) if VERSION.fullmatch(current) and "*" not in current else ""
		if latest and version_key(latest) > version_key(current):
			found.append({"site": path.name, "project": str(projects[0]), "current": current, "latest": latest, "locked": locked(path.name, sites)})
	return found


def waiting(web_root, scopes, state=STATE):
	"""The sites whose project was given a new version by itself, and that do not run it everywhere yet: [{site, package,
	from, to}]. scopes(root): what the site is published as (test, prod, target-<id>). One published since is done,
	also when the project is changed again after it"""
	found = []
	for item in read_settings(state).get("waiting") or []:
		if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and "/" not in item[key] for key in ("site", "package", "from", "to")):
			continue
		root = Path(web_root) / item["site"]
		# Put in it ("to" its version), or taken out ("to" nothing), and still so
		named = named_by(root) if root.is_dir() else None
		if named is None or (item["to"] and (item["package"].lower(), item["to"]) not in named) or (not item["to"] and item["package"].lower() in dict(named)):
			continue
		try:
			current = _versions.fingerprint(root)
			waits = any(_versions.status(root, scope, current) == "pending" and _versions.status_path(root, scope + ".json").stat().st_mtime < item.get("at", 0)
			            for scope in scopes(str(root)))
		except (OSError, ValueError):
			continue
		if waits:
			found.append({key: item[key] for key in ("site", "package", "from", "to")})
	return found


def range_text(versions):
	"""A dependency's versions in words: 18.3.1 up to 19.0.0, 18.3.1 or newer, 18.3.1"""
	versions = versions.strip()
	if not versions or versions[0] not in "[(":
		return f"{versions} or newer" if versions else ""
	low, comma, high = (part.strip() for part in versions[1:-1].partition(","))
	if not comma or low == high:
		return low
	if not high:
		return f"{low} or newer"
	high = re.sub(r"(\.0)+$", "", high)
	return f"{low + ' ' if low else ''}up to {high}" + ("" if versions[-1] == ")" else " included")


def overview(web_root, folder=FEED, own=OWN, settings=SETTINGS, states=SITES):
	"""Every package here and every one chosen from nuget.org, for Settings, Packages: each name with its versions here,
	newest first, and the sites on each; uses: every site that has it, and at which version"""
	root = Path(web_root)
	sites = {path.name: named_by(path) for path in sorted(root.iterdir() if root.is_dir() else []) if path.is_dir() and not path.is_symlink()}
	entries = chosen(settings)
	found = {}

	def shown(name):
		entry = entries.get(name.lower()) or {"online": False, "new_sites": False, "auto": False}
		return found.setdefault(name.lower(), {"name": name, "own": belongs(name, own), "online": entry["online"], "new_sites": entry["new_sites"], "auto": entry["auto"],
		                                       "description": "", "versions": [], "uses": [{"site": site, "version": version, "locked": locked(site, states)} for site, named in sites.items()
		                                                                                   for each, version in named if each == name.lower()]})

	for item in packages(folder):
		group = item["groups"][0] if item["groups"] else {"framework": "", "dependencies": {}}
		umbraco = next((versions for name, versions in group["dependencies"].items() if is_umbraco(name)), None)
		shown(item["name"])["versions"].append({"version": item["version"], "description": item["description"], "umbraco": None if umbraco is None else range_text(umbraco),
		                          "framework": ", ".join(each["framework"] for each in item["groups"] if each["framework"]), "size": os.path.getsize(item["file"]),
		                          "with_harbor": bool(find(item["name"], item["version"], own)), "sites": [site for site, named in sites.items() if names(named, item)]})
	for entry in entries.values():
		if entry["online"]:
			shown(entry["name"])
	for entry in (each for each in found.values() if each["versions"]):
		entry["versions"].sort(key=lambda item: version_key(item["version"]), reverse=True)
		entry["description"] = entry["versions"][0]["description"]
	return sorted(found.values(), key=lambda entry: (not entry["own"], entry["name"].lower()))
