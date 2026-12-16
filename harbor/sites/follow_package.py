"""VNS.Harbor in every Umbraco site's project, put in where it is missing and brought up to the one that came with this Harbor (Settings, Packages).

Only the version in the project file is changed, as text: nothing is built, published or restarted, so what runs stays as
it is. The site and its environments then wait for a publish, which takes the package along. A locked site is left out,
and said. Done after every update of Harbor (harbor/install/update.py): the package is a part of Harbor. Each night
(auto_packages.py) takes those that were locked then, or came here since.
"""
import importlib.util

from harbor.core.paths import LIB
from harbor.core.system import Stop


def helper(name):
	spec = importlib.util.spec_from_file_location(f"vns_follow_{name}", LIB / f"{name}.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def update(system, dry_run=False):
	"""Every site here that is behind or lacks it"""
	from harbor.core.templates import Site
	packages, projects = helper("local_packages"), helper("csproj_packages")
	web_root = system.path(Site("x").site_root).parent
	found = packages.behind(web_root, system.path(packages.SITES), system.path(packages.FEED))
	from harbor.sites import auto_packages
	found += auto_packages.missing(system)
	waiting = [item for item in found if not item["locked"]]
	locked = [item["site"] for item in found if item["locked"]]
	system.plan([f"{item['site']}: {packages.HARBOR_PACKAGE} {item['latest']}" for item in waiting] or [f"Look at the sites' {packages.HARBOR_PACKAGE}"])
	if not waiting:
		system.step(f"Look at the sites' {packages.HARBOR_PACKAGE}")
		system.say(f"No site's {packages.HARBOR_PACKAGE} is to be updated.")
	failed, changed = 0, []
	for item in waiting:
		system.step(f"{item['site']}: {packages.HARBOR_PACKAGE} {item['latest']}")
		if dry_run:
			system.say(f"{item['site']} would get {item['latest']}" + (f" in place of {item['current']}." if item["current"] else "."))
			continue
		try:
			projects.set_package(item["project"], packages.HARBOR_PACKAGE, item["latest"])
			system.say((f"{item['current']} is now {item['latest']}" if item["current"] else f"{item['latest']} is put") + f" in its project: publish {item['site']} and its environments to use it.")
			changed.append({"site": item["site"], "package": packages.HARBOR_PACKAGE, "from": item["current"], "to": item["latest"]})
		except (OSError, ValueError) as error:
			failed += 1
			system.warn(f"{item['site']} was not changed: {error}")
	if changed:
		auto_packages.waiting(system, changed)
	if locked:
		system.say(f"Locked, so left as they are: {', '.join(locked)}.")
	if failed:
		raise Stop(f"{failed} of {len(waiting)} sites were not changed.")
