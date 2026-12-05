"""A main site made an environment as it is laid out on a server (Convert to environment…, 1.0.196).

A main site keeps its project in its folder and runs from its publish folder (_publish), where its build and its data
are (wwwroot/media, umbraco/Data, App_Data, its appsettings). An environment has only that, in the folder itself. So
the publish folder is made the site's folder: its service and Apache config run and serve from there, and the rest (the
project, its source, scripts and Harbor's settings for it as a main site) is moved to
/var/lib/harbor/converted/<site>/<time>/, never deleted. Then a main site on another server (a copy of this one) can add
it as an environment, which adopts it as it is.

The site runs while its publish folder is copied; it is stopped only for what changed since and the switch of the two
folders, then started: about as long as a publish. A step that fails puts everything back as it was and starts it.

And back (Convert to main site…, harbor site to-environment --back): the project and its source from the last
conversion's archive in the site's folder again, what the site runs now (its build and data as they are) in the publish
folder, the service and Apache config run and serve from there, and Harbor's settings for it put back. A project cannot
be made out of a build, so only a site converted here can go back. Its folder as an environment is kept in the archive.
"""
import json
import os
from pathlib import Path
import re
import shutil
import time

from harbor.core.names import normalize_site_name, service_name
from harbor.core.system import CommandFailed, Stop
from harbor.core.templates import Site
from harbor.environments import settings

WEB_ROOT = "/var/www"
SYSTEMD = "/etc/systemd/system"
SITES = "/etc/apache2/sites-available"
CONVERTED = "/var/lib/harbor/converted"
# A main site's project copied for a site made a main site from its environment, while it is (project_source)
PROJECTS = "/var/lib/harbor/projects"
# Harbor's own of the site as a main site: its settings and scripts, its secrets
STATE = ("/var/lib/harbor/sites", "/etc/harbor/secrets")


def publish_folder(service_text, root):
	"""The folder under the site's own that its service runs from, or "" when it runs from its own folder or elsewhere"""
	found = re.search(r"^WorkingDirectory=(.+)$", service_text, re.M)
	working = (found.group(1).strip().strip('"').rstrip("/") if found else "")
	if not working.startswith(root + "/"):
		return ""
	folder = working[len(root) + 1:]
	return folder if folder and "/" not in folder and folder not in (".", "..") else ""


def moved_paths(text, root, folder):
	"""A service's or Apache config's text with the publish folder's paths made the site folder's"""
	return re.sub(re.escape(f"{root}/{folder}") + r"(?=/|\s|\"|'|$)", root, text, flags=re.M)


# The lines of a main site's service that name its publish folder; BindPaths keeps the site's own folder
RUN_LINES = ("WorkingDirectory=", "ExecStart=", "ReadWritePaths=")


def back_paths(text, root, folder, lines=None):
	"""A service's (its run lines) or Apache config's (every line) text with the site folder's paths made the publish
	folder's again"""
	path = re.compile(re.escape(root) + r"(?=/|\s|\"|'|$)")
	return "".join(path.sub(f"{root}/{folder}", line) if lines is None or line.startswith(lines) else line
				   for line in text.splitlines(keepends=True))


def last_archive(system, name):
	"""The newest conversion of the site that can be undone: (its folder, the publish folder's name), or None"""
	folder = system.path(f"{CONVERTED}/{name}")
	for archive in sorted(folder.iterdir() if folder.is_dir() else [], reverse=True):
		named = archive / "publish-folder"
		if (archive / "site").is_dir() and named.is_file() and any((archive / "site").glob("*.csproj")):
			published = named.read_text().strip()
			if published and "/" not in published and published not in (".", ".."):
				return archive, published
	return None


def back_problem(system, name):
	"""Why the site cannot be made a main site again, or "" when it can"""
	root = f"{WEB_ROOT}/{name}"
	if not system.path(root).is_dir():
		return f"Site not found: {name}"
	if any(system.path(root).glob("*.csproj")):
		return f"{name} has a project, so it is a main site."
	if system.path(f"/var/lib/vns-managed/{name}").exists():
		return f"{name} is an environment of a main site on another server: Move it out there first."
	service = system.path(f"{SYSTEMD}/{service_name(name)}.service")
	if not service.is_file() or not system.path(f"{SITES}/{name}.conf").is_file():
		return f"{name} has no service or Apache config."
	if not re.search(r"^WorkingDirectory=" + re.escape(root) + r"/?$", service.read_text(), re.M):
		return f"{name} does not run from its own folder."
	if not last_archive(system, name):
		return f"{name} was not made an environment here, so there is no project to put back."
	return ""


def problem(system, name):
	"""Why the site cannot be made an environment, or "" when it can"""
	root = f"{WEB_ROOT}/{name}"
	folder = system.path(root)
	if not folder.is_dir():
		return f"Site not found: {name}"
	if system.path(f"/var/lib/vns-managed/{name}").exists():
		return f"{name} is already an environment of a main site on another server."
	if not any(folder.glob("*.csproj")):
		return f"{name} has no project, so it is not a main site."
	if settings.target_ids(system, root):
		return f"{name} has environments. Delete or move them first: an environment has none."
	service = system.path(f"{SYSTEMD}/{service_name(name)}.service")
	if not service.is_file():
		return f"{name} has no service."
	if not system.path(f"{SITES}/{name}.conf").is_file():
		return f"{name} has no Apache config."
	published = publish_folder(service.read_text(), root)
	if not published:
		return f"{name} does not run from a publish folder in its own folder."
	if not system.path(f"{root}/{published}/appsettings.json").is_file():
		return f"{root}/{published} has no appsettings.json: it is not the site's build."
	return ""


def convert(system, name):
	name = normalize_site_name(name)
	why = problem(system, name)
	if why:
		raise Stop(why)
	root = f"{WEB_ROOT}/{name}"
	unit = service_name(name)
	service, config = system.path(f"{SYSTEMD}/{unit}.service"), system.path(f"{SITES}/{name}.conf")
	service_before, config_before = service.read_text(), config.read_text()
	folder = publish_folder(service_before, root)
	stamp = time.strftime("%Y%m%d-%H%M%S")
	# Beside the site in /var/www, so the switch is two renames; a dot keeps it out of the list of sites
	staged = system.path(f"{WEB_ROOT}/.{name}.environment")
	old = system.path(f"{WEB_ROOT}/.{name}.main-{stamp}")
	archive = system.path(f"{CONVERTED}/{name}/{stamp}")
	running = system.run("systemctl", "is-active", "--quiet", unit, check=False).ok

	copy = f"Copy {folder} while the site runs"
	switch = f"Stop the site, copy what changed and make {folder} its folder"
	start = "Run the site from its folder"
	keep = f"Move the project and its source to {CONVERTED}/{name}/{stamp}"
	system.plan([copy, switch, start, keep])

	system.step(copy)
	if os.path.lexists(staged):
		shutil.rmtree(staged, ignore_errors=True)
	rsync = ("rsync", "-aHAX", "--delete", f"{system.path(root)}/{folder}/", f"{staged}/")
	try:
		system.run(*rsync)
	except CommandFailed:
		shutil.rmtree(staged, ignore_errors=True)
		raise Stop(f"{root}/{folder} could not be copied. Nothing was changed.") from None

	switched = False
	try:
		system.step(switch)
		if running:
			system.run("systemctl", "stop", unit)
		system.run(*rsync)
		system.path(root).rename(old)
		staged.rename(system.path(root))
		switched = True
		system.step(start)
		service.write_text(moved_paths(service_before, root, folder))
		config.write_text(moved_paths(config_before, root, folder))
		system.run("systemctl", "daemon-reload")
		with system.apache_change():
			system.run("apache2ctl", "configtest")
			system.run("systemctl", "reload", "apache2")
		if running:
			system.run("systemctl", "start", unit)
	except (CommandFailed, OSError) as error:
		system.warn(f"It went wrong: {error}. Everything is put back as it was.")
		put_back(system, name, unit, root, old, staged, switched, service, config, service_before, config_before, running)
		raise Stop(f"{name} was not made an environment. It runs as before.") from None

	system.step(keep)
	archive.mkdir(parents=True, exist_ok=True)
	shutil.move(str(old), str(archive / "site"))
	(archive / "publish-folder").write_text(folder + "\n")
	for base in STATE:
		state = system.path(f"{base}/{name}")
		if state.is_dir():
			shutil.move(str(state), str(archive / Path(base).name))
	system.say(f"{name} runs from {root} now, as an environment does. Its project, source and Harbor's settings for it "
			   f"as a main site are in {CONVERTED}/{name}/{stamp}.")
	system.say("Add it as an environment of its main site on the other server: Add environment there, with this server and "
			   f"the folder {name}. It is adopted as it is.")


def put_back(system, name, unit, root, old, staged, switched, service, config, service_before, config_before, running):
	"""The site as it was: its folder, service and Apache config, and running when it ran"""
	try:
		if switched or (old.is_dir() and not system.path(root).exists()):
			if system.path(root).exists():
				system.path(root).rename(staged)
			old.rename(system.path(root))
		shutil.rmtree(staged, ignore_errors=True)
		service.write_text(service_before)
		config.write_text(config_before)
		system.run("systemctl", "daemon-reload", check=False)
		with system.apache_change():
			system.run("systemctl", "reload", "apache2", check=False)
		if running:
			system.run("systemctl", "start", unit, check=False)
	except OSError as error:
		system.warn(f"Could not put everything back: {error}. The site's folder as it was is {old}.")


def convert_back(system, name):
	name = normalize_site_name(name)
	why = back_problem(system, name)
	if why:
		raise Stop(why)
	archive, folder = last_archive(system, name)
	root = f"{WEB_ROOT}/{name}"
	old = made_main(system, name, f"{archive}/site", folder, [f"/{folder}/"], "Put the project back")
	for base in STATE:
		kept, place = archive / Path(base).name, system.path(f"{base}/{name}")
		if kept.is_dir() and not place.exists():
			place.parent.mkdir(parents=True, exist_ok=True)
			shutil.move(str(kept), str(place))
	# Its folder as an environment kept in the archive, the project there used: it is not offered again
	shutil.move(str(old), str(archive / "environment"))
	shutil.rmtree(archive / "site", ignore_errors=True)
	system.say(f"{name} is a main site again: its project in {root}, the site running from {root}/{folder}. Its folder as "
			   f"an environment is kept in {archive}/environment.")


# What of a main site's folder is not its project: its build, what a build makes, Harbor's scripts and publish notes
def project_source(system, main_name):
	"""A main site's project as an export of one environment takes it (harbor/sites/export.py project_files), copied
	to a folder of its own for a site made a main site from its environment: (that folder, the main site's publish
	folder's name). Harbor's package stays, the blocks that left the main site's environments out of its build go.
	The caller removes the folder"""
	from harbor.sites.export import EXCLUDED, FOLDERS_EXCLUDED, project_files
	main = Site(normalize_site_name(main_name))
	if len(sorted(system.path(main.site_root).glob("*.csproj"))) != 1:
		raise Stop(f"{main_name} needs exactly one project to be copied.")
	try:
		folder = settings.load_main_site(system, main).publish_folder
	except settings.SettingsError as error:
		raise Stop(str(error)) from None
	folder = "_publish" if folder == "." else folder
	# The main site's environments in its folder (_staging) are theirs, not its project
	inside = []
	for target in settings.target_ids(system, main.site_root):
		try:
			local = (settings.values(system, main.site_root, target) or {}).get("LOCAL_PATH", "").rstrip("/")
		except settings.SettingsError:
			continue
		if local:
			inside.append(str(system.path(local)))
	staged = f"{PROJECTS}/{main.name}-{os.getpid()}"
	shutil.rmtree(system.path(staged), ignore_errors=True)
	system.path(PROJECTS).mkdir(parents=True, exist_ok=True)
	project_files(system, main, inside, system.path(staged))
	for csproj in system.path(staged).glob("*.csproj"):
		text = csproj.read_text(encoding="utf-8-sig", errors="replace")
		changed = EXCLUDED.sub("", FOLDERS_EXCLUDED.sub("", text))
		if changed != text:
			csproj.write_text(changed, encoding="utf-8")
	return staged, folder


def from_main(system, name, main_name):
	"""A site of its own that was an environment of main_name here (Remove…, Make it a main site): the main site's
	project and source in its folder, what it runs now (its build and data) in the publish folder, its service and Apache
	config run and serve from there, and its own appsettings the project's, so a build of it keeps its connections"""
	staged, folder = project_source(system, main_name)
	try:
		from_project(system, name, staged, folder, [], normalize_site_name(main_name), settings.migrated(system, f"{WEB_ROOT}/{normalize_site_name(main_name)}"))
	finally:
		shutil.rmtree(system.path(staged), ignore_errors=True)


def from_project(system, name, source, folder, exclude, made_from, migrated):
	"""from_main with the project in a folder on this server: the main site's own, or one sent from the server it is on
	(harbor site to-environment --back --project-from, for an environment on another server)"""
	name = normalize_site_name(name)
	root = f"{WEB_ROOT}/{name}"
	if not system.path(source).is_dir() or len(sorted(system.path(source).glob("*.csproj"))) != 1:
		raise Stop(f"{source} has no project.")
	if not folder or "/" in folder or folder in (".", ".."):
		raise Stop(f"Not a publish folder: {folder}")
	why = back_problem(system, name)
	if why and not why.endswith("there is no project to put back."):
		raise Stop(why)
	kept = {path.name: path.read_bytes() for path in sorted(system.path(root).glob("appsettings*.json"))}
	old = made_main(system, name, system.path(source), folder, exclude, f"Copy {made_from}'s project")
	# Its own settings, not the main site's: a build copies them into what it publishes
	for stale in system.path(root).glob("appsettings*.json"):
		stale.unlink()
	for file, content in kept.items():
		system.path(f"{root}/{file}").write_bytes(content)
	state = system.path(f"/var/lib/harbor/sites/{name}")
	if migrated and not (state / "migrated.json").exists():
		state.mkdir(parents=True, exist_ok=True)
		(state / "migrated.json").write_text(json.dumps({"time": time.strftime("%Y%m%d-%H%M%S"), "changed": [], "own": [],
															"made_from": made_from}, indent=2) + "\n")
		if not (state / "site.json").exists():
			(state / "site.json").write_text(json.dumps({"scripts": [], "targets": {}}, indent=2) + "\n")
	archive = system.path(f"{CONVERTED}/{name}/{time.strftime('%Y%m%d-%H%M%S')}")
	archive.mkdir(parents=True, exist_ok=True)
	shutil.move(str(old), str(archive / "environment"))
	system.say(f"{name} is a main site of its own: {made_from}'s project in {root}, the site running from {root}/{folder}. "
			   f"Its folder as an environment is kept in {archive}/environment.")


def made_main(system, name, source, folder, exclude, copied):
	"""The site's folder made a main site's: the project in source (a folder on this machine, less exclude) in it, what it runs now in folder, the service
	and Apache config running and serving from there. Its folder as it was, set aside, is given back"""
	root = f"{WEB_ROOT}/{name}"
	unit = service_name(name)
	service, config = system.path(f"{SYSTEMD}/{unit}.service"), system.path(f"{SITES}/{name}.conf")
	service_before, config_before = service.read_text(), config.read_text()
	stamp = time.strftime("%Y%m%d-%H%M%S")
	staged = system.path(f"{WEB_ROOT}/.{name}.main")
	old = system.path(f"{WEB_ROOT}/.{name}.environment-{stamp}")
	running = system.run("systemctl", "is-active", "--quiet", unit, check=False).ok

	copy = f"{copied} and copy the site into {folder} while it runs"
	switch = f"Stop the site, copy what changed and make {folder} what it runs"
	start = f"Run the site from {folder}"
	system.plan([copy, switch, start, "Make it a main site in Harbor"])

	system.step(copy)
	if os.path.lexists(staged):
		shutil.rmtree(staged, ignore_errors=True)
	rsync = ("rsync", "-aHAX", "--delete", f"{system.path(root)}/", f"{staged}/{folder}/")
	try:
		system.run("rsync", "-aHAX", *(argument for path in exclude for argument in ("--exclude", path)),
				   f"{source}/", f"{staged}/")
		system.run(*rsync)
	except CommandFailed:
		shutil.rmtree(staged, ignore_errors=True)
		raise Stop(f"{name} could not be copied. Nothing was changed.") from None

	switched = False
	try:
		system.step(switch)
		if running:
			system.run("systemctl", "stop", unit)
		system.run(*rsync)
		system.path(root).rename(old)
		staged.rename(system.path(root))
		switched = True
		system.step(start)
		service.write_text(back_paths(service_before, root, folder, RUN_LINES))
		config.write_text(back_paths(config_before, root, folder))
		system.run("systemctl", "daemon-reload")
		with system.apache_change():
			system.run("apache2ctl", "configtest")
			system.run("systemctl", "reload", "apache2")
		if running:
			system.run("systemctl", "start", unit)
	except (CommandFailed, OSError) as error:
		system.warn(f"It went wrong: {error}. Everything is put back as it was.")
		put_back(system, name, unit, root, old, staged, switched, service, config, service_before, config_before, running)
		raise Stop(f"{name} was not made a main site. It runs as before.") from None
	system.step("Make it a main site in Harbor")
	return old
