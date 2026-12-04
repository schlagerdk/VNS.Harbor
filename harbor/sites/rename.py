"""A site renamed on this server, when its name was a mistake: its folder, its service, its Apache config, the root its
service runs in, its certificate's folder, Harbor's records of it, its Blocking rules and its secrets follow the new
name. Its binding, aliases, port and data stay as they are (Change bindings changes the binding).

Its environments stay where they are and keep their own names: one on this server in the site's folder (_test) has its
service and Apache config pointed at the new folder, one on another server is noted there as the new name's, and the
VNS.Harbor package of each is told its site's new name (vns-harbor.json). Not a site managed from another server (its
name is that server's), nor the admin site. If a step fails, the site runs as before under its old name.

An environment on this server can be renamed too (rename_environment): its service, Apache config, the root its service
runs in and its certificate's folder follow its new name; its binding and folder stay.
"""
import os
from pathlib import Path
import re
import shlex
import shutil

from harbor.core.bindings import validate_project_name
from harbor.core.names import normalize_site_name, service_name
from harbor.core.site_config import ACME, ACME_FOLDERS, SSL_ON
from harbor.core.system import CommandFailed, Stop
from harbor.core.templates import Site
from harbor.environments import settings
from harbor.state.store import SECRETS, STATE

ROOTS = "/var/lib/vns-roots"
GATES = "/var/lib/harbor/gate"
MANAGED = "/var/lib/vns-managed"


def valid(name):
	try:
		return normalize_site_name(name)
	except ValueError:
		raise Stop(f"Invalid site name: {name}. Use a DNS name containing only letters, numbers, dots and hyphens.") from None


def paths_renamed(text, old_root, new_root):
	"""The site's folder in a text, under its new name: only where the whole folder is meant, not another one that
	starts with it (/var/www/shop.dk is not /var/www/shop.dk.old)"""
	if old_root == new_root:
		return text
	return re.sub(re.escape(old_root) + r"(?![\w.-])", lambda match: new_root, text)


def service_renamed(text, old, new, old_root, new_root):
	text = paths_renamed(text, old_root, new_root)
	text = re.sub(rf"(?m)^(Description=.*\[){re.escape(old)}\]", lambda match: f"{match[1]}{new}]", text)
	text = re.sub(rf"(?m)^(SyslogIdentifier=){re.escape(service_name(old))}$", lambda match: f"{match[1]}{service_name(new)}", text)
	return re.sub(rf"vns-roots/{re.escape(old)}(?![\w.-])", lambda match: f"vns-roots/{new}", text)


def config_renamed(text, old, new, old_root, new_root, certificate=True):
	"""Its folder, its logs' names and its certificate's files under the new name (certificate False: they stay where
	acme.sh keeps them); its ServerName and aliases stay"""
	text = paths_renamed(text, old_root, new_root)
	text = re.sub(rf"(/var/log/apache2/){re.escape(old)}-", lambda match: f"{match[1]}{new}-", text)
	if not certificate:
		return re.sub(rf"(?m)^([ \t]*Use HarborGate ){re.escape(old)}$", lambda match: f"{match[1]}{new}", text)
	text = re.sub(rf"(/etc/ssl/certs/){re.escape(old)}_ecc/{re.escape(old)}\.key", lambda match: f"{match[1]}{new}_ecc/{new}.key", text)
	text = re.sub(rf"(/etc/ssl/certs/){re.escape(old)}_ecc/", lambda match: f"{match[1]}{new}_ecc/", text)
	return re.sub(rf"(?m)^([ \t]*Use HarborGate ){re.escape(old)}$", lambda match: f"{match[1]}{new}", text)


def binding_of(text):
	return next((line.split()[1] for line in text.splitlines() if line.split()[:1] == ["ServerName"] and len(line.split()) > 1), "")


def moves_of(site, renamed):
	"""What is moved: its folder, and Harbor's records of it (its state, secrets and Blocking rules), the root its
	service runs in and its certificate's folder"""
	old, new = site.name, renamed.name
	return [(site.site_root, renamed.site_root), (f"{ROOTS}/{old}", f"{ROOTS}/{new}"), (f"{STATE}/{old}", f"{STATE}/{new}"),
	        (f"{SECRETS}/{old}", f"{SECRETS}/{new}"), (f"{GATES}/{old}.json", f"{GATES}/{new}.json"),
	        (site.certificate_directory, renamed.certificate_directory)]


def acme_folder(system, path):
	"""A certificate's folder that acme.sh keeps the certificate in itself (its <domain>.conf there, as on servers set
	up before /etc/ssl/data): it is acme.sh's, never moved, or it no longer finds the certificate to renew"""
	folder = system.path(path)
	domain = folder.name[:-len("_ecc")] if folder.name.endswith("_ecc") else folder.name
	# Its own domain's: a copy of the folder under another name has the old domain's files, and is not acme.sh's
	return (folder / f"{domain}.conf").is_file()


def unit_taken(system, name):
	"""Where a name is had here already, by a site or an environment: its folder, service, config, root, certificate's
	folder (not acme.sh's own, which a site of that name uses where it is) or Harbor's records; "" when it is free"""
	unit = Site(name)
	return next((path for path in (unit.site_root, unit.config_path, unit.service_path, f"{ROOTS}/{name}", unit.certificate_directory,
	                               f"{STATE}/{name}", f"{SECRETS}/{name}", f"{GATES}/{name}.json")
	             if os.path.lexists(system.path(path)) and not (path == unit.certificate_directory and acme_folder(system, path))), "")


def environments(system, site_root):
	return [settings.load(system, site_root, target) for target in settings.target_ids(system, site_root)]


def inside(environment, root):
	"""An environment on this server whose folder is in the site's (_test): it moves with it"""
	return environment.local and (environment.root == root or environment.root.startswith(root + "/"))


def project_of(system, site_root):
	"""The C# project in a site's folder (its name, without .csproj), or "" without one, or with several"""
	projects = sorted(system.path(site_root).glob("*.csproj"))
	return projects[0].stem if len(projects) == 1 else ""


def root_namespace(project):
	"""The namespace dotnet gives a project of that name when its file names none: what its code was made with"""
	parts = [re.sub(r"[^A-Za-z0-9_]", "_", part) for part in project.split(".")]
	return ".".join(f"_{part}" if part[:1].isdigit() else part for part in parts)


def refused(system, old, new, project=""):
	"""Why a site cannot be given a name (and its C# project another, project), raised as Stop; nothing is changed. Its
	Rename… dialog asks it while a name is typed (harbor site rename --check), so its button is off before the rename is
	tried"""
	old, new = valid(old), valid(new)
	site = Site(old)
	if not system.path(site.site_root).is_dir() or not system.path(site.config_path).is_file():
		raise Stop(f"No site {old} here.")
	current = project_of(system, site.site_root)
	if project:
		try:
			validate_project_name(project)
		except ValueError as error:
			raise Stop(str(error)) from None
		if not current:
			raise Stop(f"{old} has no C# project (or more than one) to rename.")
	renames_project = bool(project) and project != current
	if old == new and not renames_project:
		raise Stop(f"{old} is its name already.")
	taken = unit_taken(system, new) if old != new else ""
	if taken:
		raise Stop(f"{new} is taken here already: {taken} exists.")
	if os.path.lexists(system.path(f"{MANAGED}/{old}")):
		raise Stop(f"{old} is managed from another server: it is renamed there.")
	service = system.path(site.service_path)
	if service.is_file() and "/opt/harbor" in service.read_text():
		raise Stop(f"{old} is Harbor's admin site: it keeps its name.")
	return old, new


def problem(system, old, new, project=""):
	"""Why a site cannot be given a name, or "" when it can"""
	try:
		refused(system, old, new, project)
	except Stop as stop:
		return str(stop)
	return ""


class Undo:
	"""What a rename did, undone in the reverse order when a later step fails: files written back as they were, and
	what was moved, moved back"""

	def __init__(self, system):
		self.system = system
		self.moved = []
		self.written = []

	def move(self, source, target):
		if os.path.lexists(self.system.path(source)):
			shutil.move(self.system.path(source), self.system.path(target))
			self.moved.append((source, target))

	def write(self, path, data):
		"""A file changed, its bytes kept to put back (path: where it is now, as the server names it, or a Path already
		found there)"""
		path = path if isinstance(path, Path) else self.system.path(path)
		self.written.append((path, path.read_bytes() if path.is_file() else None))
		if isinstance(data, str):
			path.write_text(data)
		else:
			path.write_bytes(data)

	def back(self):
		for path, before in reversed(self.written):
			if before is None:
				path.unlink(missing_ok=True)
			else:
				path.write_bytes(before)
		for source, target in reversed(self.moved):
			if os.path.lexists(self.system.path(target)) and not os.path.lexists(self.system.path(source)):
				shutil.move(self.system.path(target), self.system.path(source))


def install_certificate(system, binding, unit):
	"""acme.sh renews it into its new folder from now on"""
	installed = system.run(ACME, *ACME_FOLDERS, "--install-cert", "-d", binding.lower(), "--key-file", unit.key_file,
	                       "--fullchain-file", unit.certificate_file, "--reloadcmd", "systemctl reload apache2", check=False)
	if not installed.ok:
		system.warn(f"acme.sh does not know the certificate of {binding}: it is in its new folder, and Issue certificate renews it.")


class Renaming:
	"""One unit (a site, or an environment here) renamed: its service and Apache config under the new name, and put back
	as they were when a step fails"""

	def __init__(self, system, old, new, old_root, new_root, others=()):
		self.system, self.old, self.new, self.old_root, self.new_root = system, old, new, old_root, new_root
		self.unit, self.renamed = Site(old), Site(new)
		self.old_conf, self.new_conf = system.path(self.unit.config_path), system.path(self.renamed.config_path)
		self.old_service, self.new_service = system.path(self.unit.service_path), system.path(self.renamed.service_path)
		self.has_service = self.old_service.is_file()
		self.service_text = self.old_service.read_text() if self.has_service else ""
		self.conf_text = self.old_conf.read_text()
		self.https = bool(SSL_ON.search(self.conf_text))
		self.binding = binding_of(self.conf_text)
		self.old_unit, self.new_unit = service_name(old), service_name(new)
		# Other services that stop while it is renamed and start again after (its environments in its folder)
		self.others = list(others)
		self.undo = Undo(system)
		self.certificate_kept = False

	def quiet(self, *argv):
		return self.system.run(*argv, check=False, capture=True)

	def stop(self):
		for unit in [*([self.old_unit] if self.has_service else []), *self.others]:
			self.system.run("systemctl", "stop", unit)

	def move_certificate(self):
		# Where acme.sh keeps the certificate itself, it stays, and the config keeps using it there
		if acme_folder(self.system, self.unit.certificate_directory):
			self.certificate_kept = True
			return
		# The new name's folder is acme.sh's own (a name given back): the config uses that one, and this is left
		if acme_folder(self.system, self.renamed.certificate_directory):
			return
		self.undo.move(self.unit.certificate_directory, self.renamed.certificate_directory)
		# Its certificate's key named after it too, before Apache reads the new config
		key = f"{self.renamed.certificate_directory}/{self.old}.key"
		if self.system.path(key).is_file():
			self.undo.move(key, self.renamed.key_file)

	def switch(self):
		"""Its service and config written under the new name, and Apache and systemd told"""
		if self.has_service:
			self.quiet("systemctl", "disable", self.old_unit)
			self.new_service.write_text(service_renamed(self.service_text, self.old, self.new, self.old_root, self.new_root))
			self.old_service.unlink()
		self.quiet("a2dissite", f"{self.old}.conf")
		self.new_conf.write_text(config_renamed(self.conf_text, self.old, self.new, self.old_root, self.new_root, not self.certificate_kept))
		self.old_conf.unlink()

	def start(self):
		self.system.run("systemctl", "daemon-reload")
		if self.has_service:
			self.system.run("systemctl", "enable", self.new_unit, capture=True)
		self.system.run("a2ensite", f"{self.new}.conf", capture=True)
		self.system.run("apache2ctl", "configtest")
		self.system.run("systemctl", "reload", "apache2")
		for unit in [*([self.new_unit] if self.has_service else []), *self.others]:
			self.system.run("systemctl", "start", unit)

	def put_back(self):
		self.system.warn(f"The rename failed. {self.old} is put back as it was.")
		self.quiet("systemctl", "stop", self.new_unit)
		self.quiet("systemctl", "disable", self.new_unit)
		self.quiet("a2dissite", f"{self.new}.conf")
		self.undo.back()
		self.new_service.unlink(missing_ok=True)
		self.new_conf.unlink(missing_ok=True)
		self.old_conf.write_text(self.conf_text)
		if self.has_service:
			self.old_service.write_text(self.service_text)
		self.quiet("systemctl", "daemon-reload")
		self.quiet("a2ensite", f"{self.old}.conf")
		if self.has_service:
			self.quiet("systemctl", "enable", self.old_unit)
		if self.quiet("apache2ctl", "configtest").ok:
			self.quiet("systemctl", "reload", "apache2")
		for unit in [*([self.old_unit] if self.has_service else []), *self.others]:
			self.quiet("systemctl", "start", unit)

	def certificate(self, binding=""):
		binding = self.binding or binding
		if self.https and binding and not self.certificate_kept and self.system.path(self.renamed.certificate_directory).is_dir():
			self.system.step("Its certificate under the new name")
			install_certificate(self.system, binding, self.renamed)


def failed(renaming, error):
	renaming.put_back()
	if isinstance(error, CommandFailed):
		raise Stop("", error.result.returncode or 1) from None
	raise error


def rename_project(system, root, old, new, undo):
	"""A C# project given a new name in its folder: its file, the solution that names it and the scripts that build it.
	Its namespace stays what its code was made with; the dll the build makes takes the new name, and each publish then
	runs that one (on the main site and every environment)"""
	project = system.path(f"{root}/{old}.csproj")
	text = project.read_text()
	if not re.search(r"<RootNamespace>", text):
		text = re.sub(r"(<PropertyGroup[^>]*>)", lambda match: f"{match[1]}\n\t\t<RootNamespace>{root_namespace(old)}</RootNamespace>", text, count=1)
	# Moved first and then written, so a failed rename writes it back and then moves it back
	undo.move(f"{root}/{old}.csproj", f"{root}/{new}.csproj")
	undo.write(f"{root}/{new}.csproj", text)
	named = re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(old)}(\.csproj|\.dll)\b")
	for path in [*system.path(root).glob("*.sln"), *system.path(root).glob("*.slnx"), *system.path(f"{root}/scripts").rglob("*.sh")]:
		if path.is_file() and not path.is_symlink():
			before = path.read_text(errors="surrogateescape")
			after = named.sub(lambda match: new + match[1], before)
			if path.suffix in (".sln", ".slnx"):
				after = re.sub(rf'"{re.escape(old)}"', f'"{new}"', after)
			if after != before:
				undo.write(path, after)


def binding_follows(system, config, new, change):
	"""Its binding the new name too, as Change bindings changes it (its certificate issued for it when it has HTTPS),
	its aliases (in its Apache config's text) kept. A binding that cannot be changed leaves the rename done, and says
	why"""
	from harbor.core.bindings import aliases_in_config
	aliases = " ".join(aliases_in_config(config))
	system.step(f"Its binding {new}")
	try:
		change(aliases)
	except (Stop, CommandFailed) as error:
		reason = str(error) if isinstance(error, Stop) else ""
		system.warn(f"Its binding stays as it was{': ' + reason if reason else ''}. Change bindings changes it.")


def rename_site(system, old, new, project="", binding=False):
	"""binding: its binding the new name too, when it is the old name"""
	old, new = refused(system, old, new, project)
	current = project_of(system, Site(old).site_root)
	if old == new:
		# Only its project: nothing runs it under its new name until it is published
		undo = Undo(system)
		system.plan([f"Rename its project to {project}"])
		system.step(f"Rename its project to {project}")
		try:
			rename_project(system, Site(old).site_root, current, project, undo)
		except BaseException:
			undo.back()
			raise
		system.say(f"Its project is {project} now. Publish it, and its environments: each then runs {project}.dll.")
		return
	site, renamed = Site(old), Site(new)
	old_root, new_root = site.site_root, renamed.site_root
	found = environments(system, old_root)
	# Its environments here in its folder (_test): their services stop while the folder moves, and then point at it
	along = [environment for environment in found if inside(environment, old_root)]
	units = [service_name(environment.FOLDER) for environment in along if system.path(Site(environment.FOLDER).service_path).is_file()]
	elsewhere = [environment for environment in found if not environment.local and not environment.windows]
	renaming = Renaming(system, old, new, old_root, new_root, units)
	undo = renaming.undo

	binding = binding and renaming.binding.lower() == old
	system.plan([*([f"Stop {old}"] if renaming.has_service or units else []), f"Move its folder to {new_root}", "Its service and Apache config under the new name",
	             *(["Its environments told its new name"] if found else []), *(["Its certificate under the new name"] if renaming.https and not binding else []),
	             *([f"Its binding {new}"] if binding else [])])
	try:
		if renaming.has_service or units:
			system.step(f"Stop {old}")
			renaming.stop()
		system.step(f"Move its folder to {new_root}")
		# Its folder, and Harbor's records of it (its state, secrets and Blocking rules) with it
		for source, target in moves_of(site, renamed)[:-1]:
			undo.move(source, target)
		renaming.move_certificate()
		if project and project != current:
			rename_project(system, new_root, current, project, undo)
		# A site from before Harbor kept its settings itself: its own scripts name its folder, its environments' too
		# (scripts/targets/<id>/publish_prod.sh), as Harbor's copy of their settings does
		for path in [*system.path(f"{new_root}/scripts").rglob("*.sh"), *system.path(f"{STATE}/{new}/environments").glob("*.json")]:
			if path.is_file() and not path.is_symlink():
				text = path.read_text()
				if paths_renamed(text, old_root, new_root) != text:
					undo.write(path, paths_renamed(text, old_root, new_root))
		# A Python site's virtual environment names its folder in its programs' first line
		for folder in ("venv/bin", ".venv/bin"):
			for path in system.path(f"{new_root}/{folder}").glob("*"):
				if path.is_file() and not path.is_symlink():
					raw = path.read_bytes()
					if old_root.encode() in raw and b"\0" not in raw:
						undo.write(path, paths_renamed(raw.decode("utf-8", "surrogateescape"), old_root, new_root).encode("utf-8", "surrogateescape"))
		system.step("Its service and Apache config under the new name")
		renaming.switch()
		# Its environments here keep their names: their service and config only point at the folder's new name
		for environment in along:
			unit = Site(environment.FOLDER)
			for path in (unit.service_path, unit.config_path):
				if system.path(path).is_file():
					undo.write(path, paths_renamed(system.path(path).read_text(), old_root, new_root))
		renaming.start()
	except BaseException as error:
		failed(renaming, error)
	if found:
		system.step("Its environments told its new name")
		# On another server, the note that says whose environment it is (shown there, and read by the admin here)
		for environment in elsewhere:
			note = f"{MANAGED}/{environment.FOLDER}"
			command = f"[ ! -f {note} ] || sed -i '1s/.*/{new}/' {note}"
			if not settings.remote_exec(system, environment, f"sh -c \"{command}\"", check=False, capture=True).ok:
				system.warn(f"{environment.FOLDER} on {environment.IP} was not told: it is when the admin here next reads its status.")
	# The VNS.Harbor package of each, where it is there: the site's name it asks Harbor with
	from harbor.umbraco.backoffice import reconnect
	reconnect(system, new, ["main", *(environment.id for environment in found)], restart=True)
	if binding:
		from harbor.sites.bindings import change_binding
		binding_follows(system, renaming.conf_text, new, lambda aliases: change_binding(system, new, new, aliases, yes=True))
	else:
		renaming.certificate()
	system.say(f"{old} is {new} now, in {new_root}: its binding {renaming.binding or '(none)'}"
	           + (", port and data are as they were." if renaming.has_service else " and files are as they were."))
	if project and project != current:
		system.say(f"Its project is {project} now. Publish it, and its environments: each then runs {project}.dll.")


def environment_refused(system, name, target, new):
	"""Why an environment cannot be given a name, raised as Stop; nothing is changed. Only one on this server"""
	site = Site(valid(name))
	environment = settings.load(system, site.site_root, target)
	new = valid(new)
	old = environment.FOLDER
	if new == old:
		raise Stop(f"{old} is its name already.")
	if environment.windows:
		raise Stop(f"{old} is an IIS site on Windows: its name is IIS's.")
	if not environment.local:
		# On another Linux server: asked there
		answer = settings.remote_exec(system, environment, "bash -s", input=remote_check(old, new), check=False, capture=True)
		said = ((answer.stdout or "").strip().splitlines() or [""])[-1]
		if not answer.ok or said != "ok":
			raise Stop(said if said and said != "ok" else f"{environment.IP} could not be asked: {(answer.stderr or '').strip()[-200:]}")
		return site, environment, new
	taken = unit_taken(system, new)
	if taken:
		raise Stop(f"{new} is taken here already: {taken} exists.")
	if not system.path(Site(old).config_path).is_file():
		raise Stop(f"{old} has no Apache config here.")
	return site, environment, new


def environment_problem(system, name, target, new):
	try:
		environment_refused(system, name, target, new)
	except Stop as stop:
		return str(stop)
	return ""


def remote_check(old, new):
	"""What says, on the environment's server, whether its name can be new there: "ok", or why not"""
	return f"""OLD={shlex.quote(old)} NEW={shlex.quote(new)}
[[ -f /etc/apache2/sites-available/$OLD.conf ]] || {{ echo "$OLD has no Apache config there."; exit 0; }}
for path in /var/www/$NEW /etc/apache2/sites-available/$NEW.conf /etc/systemd/system/$NEW.service /var/lib/vns-roots/$NEW /var/lib/vns-managed/$NEW /var/lib/harbor/sites/$NEW; do
	[[ ! -e $path ]] || {{ echo "$NEW is taken there already: $path exists."; exit 0; }}
done
# acme.sh's own folder for that name (a name given back) is not taken: the config uses it where it is
[[ ! -e /etc/ssl/certs/${{NEW}}_ecc || -f /etc/ssl/certs/${{NEW}}_ecc/$NEW.conf ]] || {{ echo "$NEW is taken there already: /etc/ssl/certs/${{NEW}}_ecc exists."; exit 0; }}
echo ok
"""


# The rename on the environment's server, with OLD, NEW, MOVE_CERTIFICATE (y/n) and the service's and Apache config's
# texts before and after (base64) set before it. A step that fails puts everything back there as it was
REMOTE_RENAME = r"""set -euo pipefail
moved=()
move() {
	[[ -e $1 || -L $1 ]] || return 0
	mv "$1" "$2"
	moved+=("$1|$2")
}
put_back() {
	trap - ERR
	echo "The rename failed. ${OLD} is put back as it was." >&2
	systemctl stop "${NEW}" >/dev/null 2>&1 || true
	systemctl disable "${NEW}" >/dev/null 2>&1 || true
	a2dissite "${NEW}.conf" >/dev/null 2>&1 || true
	rm -f "/etc/systemd/system/${NEW}.service" "/etc/apache2/sites-available/${NEW}.conf"
	for ((i = ${#moved[@]} - 1; i >= 0; i--)); do
		source=${moved[i]%%|*} target=${moved[i]#*|}
		[[ ! -e $target || -e $source ]] || mv "$target" "$source"
	done
	printf '%s' "${OLD_CONF}" | base64 -d >"/etc/apache2/sites-available/${OLD}.conf"
	[[ -z ${OLD_SERVICE} ]] || printf '%s' "${OLD_SERVICE}" | base64 -d >"/etc/systemd/system/${OLD}.service"
	systemctl daemon-reload || true
	a2ensite "${OLD}.conf" >/dev/null 2>&1 || true
	[[ -z ${OLD_SERVICE} ]] || systemctl enable "${OLD}" >/dev/null 2>&1 || true
	if apache2ctl configtest >/dev/null 2>&1; then systemctl reload apache2 || true; fi
	[[ -z ${OLD_SERVICE} ]] || systemctl start "${OLD}" || true
	exit 1
}
trap put_back ERR
[[ -z ${OLD_SERVICE} ]] || systemctl stop "${OLD}"
move "/var/www/${OLD}" "/var/www/${NEW}"
move "/var/lib/vns-roots/${OLD}" "/var/lib/vns-roots/${NEW}"
move "/var/lib/vns-managed/${OLD}" "/var/lib/vns-managed/${NEW}"
move "/var/lib/harbor/sites/${OLD}" "/var/lib/harbor/sites/${NEW}"
move "/var/lib/harbor/gate/${OLD}.json" "/var/lib/harbor/gate/${NEW}.json"
move "/etc/harbor/secrets/sites/${OLD}" "/etc/harbor/secrets/sites/${NEW}"
if [[ ${MOVE_CERTIFICATE} == y ]]; then
	move "/etc/ssl/certs/${OLD}_ecc" "/etc/ssl/certs/${NEW}_ecc"
	move "/etc/ssl/certs/${NEW}_ecc/${OLD}.key" "/etc/ssl/certs/${NEW}_ecc/${NEW}.key"
fi
if [[ -n ${OLD_SERVICE} ]]; then
	systemctl disable "${OLD}" >/dev/null 2>&1 || true
	printf '%s' "${NEW_SERVICE}" | base64 -d >"/etc/systemd/system/${NEW}.service"
	rm -f "/etc/systemd/system/${OLD}.service"
fi
a2dissite "${OLD}.conf" >/dev/null 2>&1 || true
printf '%s' "${NEW_CONF}" | base64 -d >"/etc/apache2/sites-available/${NEW}.conf"
rm -f "/etc/apache2/sites-available/${OLD}.conf"
systemctl daemon-reload
[[ -z ${OLD_SERVICE} ]] || systemctl enable "${NEW}" >/dev/null
a2ensite "${NEW}.conf" >/dev/null
apache2ctl configtest
systemctl reload apache2
[[ -z ${OLD_SERVICE} ]] || systemctl start "${NEW}"
trap - ERR
"""


def rename_remote_environment(system, site, environment, new, binding):
	"""An environment on another Linux server given a new name there: its folder (/var/www/<name>), service, Apache
	config, root, the note that it is managed from here, and its certificate's folder; put back there when a step
	fails. Its binding stays, or follows (binding)"""
	import base64
	old = environment.FOLDER

	def read(path):
		answer = settings.remote_exec(system, environment, f"cat {shlex.quote(path)}", check=False, capture=True)
		return answer.stdout if answer.ok else ""

	def there(command):
		return settings.remote_exec(system, environment, command, check=False, capture=True).ok

	service_text, conf_text = read(Site(old).service_path), read(Site(old).config_path)
	if not conf_text:
		raise Stop(f"{old} has no Apache config on {environment.IP}.")
	# acme.sh's own folder (its <domain>.conf there) stays where it is, and the config keeps using it
	acme = there(f"test -f /etc/ssl/certs/{old}_ecc/{old}.conf")
	new_acme = there(f"test -f /etc/ssl/certs/{new}_ecc/{new}.conf")
	https = bool(SSL_ON.search(conf_text))
	old_root, new_root = Site(old).site_root, Site(new).site_root
	binding = binding and (binding_of(conf_text) or environment.BINDING).lower() == old
	new_service = service_renamed(service_text, old, new, old_root, new_root) if service_text else ""
	new_conf = config_renamed(conf_text, old, new, old_root, new_root, certificate=not acme)
	encoded = lambda text: base64.b64encode(text.encode()).decode()
	variables = {"OLD": old, "NEW": new, "MOVE_CERTIFICATE": "n" if acme or new_acme else "y", "OLD_SERVICE": encoded(service_text) if service_text else "",
	             "NEW_SERVICE": encoded(new_service), "OLD_CONF": encoded(conf_text), "NEW_CONF": encoded(new_conf)}
	moves_certificate = https and not acme and not new_acme and not binding
	system.plan([f"Rename it on {environment.IP}", *(["Its certificate under the new name"] if moves_certificate else []), *([f"Its binding {new}"] if binding else [])])
	system.step(f"Rename it on {environment.IP}")
	script = "".join(f"{key}={shlex.quote(value)}\n" for key, value in variables.items()) + REMOTE_RENAME
	if not settings.remote_exec(system, environment, "bash -s", input=script, check=False).ok:
		raise Stop(f"The rename on {environment.IP} failed: {old} runs there as before.")
	# Its settings here: its new name (in its script while the site has one, else in Harbor's copy)
	settings.update(system, site.site_root, environment.id, {"FOLDER": new})
	if binding:
		from harbor.environments.bindings import change_binding
		binding_follows(system, conf_text, new, lambda aliases: change_binding(system, site.name, new, aliases, yes=True, target=environment.id))
	elif moves_certificate and environment.BINDING:
		system.step("Its certificate under the new name")
		unit = Site(new)
		command = " ".join(shlex.quote(part) for part in (ACME, *ACME_FOLDERS, "--install-cert", "-d", environment.BINDING.lower(), "--key-file", unit.key_file,
		                                                  "--fullchain-file", unit.certificate_file, "--reloadcmd", "systemctl reload apache2"))
		if not settings.remote_exec(system, environment, command, check=False).ok:
			system.warn(f"acme.sh there does not know the certificate of {environment.BINDING}: it is in its new folder, and Issue certificate renews it.")
	system.say(f"{old} is {new} now on {environment.IP}, in {new_root}: its binding {environment.BINDING or '(none)'}"
	           + (", port and data are as they were." if service_text else " and files are as they were."))


def rename_environment(system, name, target, new, binding=False):
	"""An environment on this server given a new name: its service, Apache config, root and certificate's folder. Its
	folder too when it is named after it (/var/www/<name>, an environment moved to a folder of its own). binding: its
	binding the new name too, when it is the old name"""
	site, environment, new = environment_refused(system, name, target, new)
	if not environment.local:
		return rename_remote_environment(system, site, environment, new, binding)
	old = environment.FOLDER
	old_root = environment.root
	new_root = Site(new).site_root if old_root == Site(old).site_root else old_root
	renaming = Renaming(system, old, new, old_root, new_root)
	undo = renaming.undo
	binding = binding and (renaming.binding or environment.BINDING).lower() == old
	system.plan([*([f"Stop {old}"] if renaming.has_service else []), "Its service and Apache config under the new name",
	             *(["Its certificate under the new name"] if renaming.https and not binding else []), *([f"Its binding {new}"] if binding else [])])
	try:
		if renaming.has_service:
			system.step(f"Stop {old}")
			renaming.stop()
		system.step("Its service and Apache config under the new name")
		if new_root != old_root:
			undo.move(old_root, new_root)
		undo.move(f"{ROOTS}/{old}", f"{ROOTS}/{new}")
		renaming.move_certificate()
		# Its settings: its new name, and its folder when that moved (in its script while the site has one, else in
		# Harbor's copy); kept as they were to put back
		for path in (settings.settings_script(site.site_root, target), f"{STATE}/{site.name}/environments/{target}.json"):
			if system.path(path).is_file():
				undo.write(path, system.path(path).read_bytes())
		settings.update(system, site.site_root, target, {"FOLDER": new, **({"LOCAL_PATH": new_root} if new_root != old_root else {})})
		renaming.switch()
		renaming.start()
	except BaseException as error:
		failed(renaming, error)
	if binding:
		from harbor.environments.bindings import change_binding
		binding_follows(system, renaming.conf_text, new, lambda aliases: change_binding(system, site.name, new, aliases, yes=True, target=target))
	else:
		renaming.certificate(environment.BINDING)
	system.say(f"{old} is {new} now: its binding {renaming.binding or environment.BINDING or '(none)'} and folder {new_root}"
	           + (", port and data are as they were." if renaming.has_service else " and files are as they were."))
