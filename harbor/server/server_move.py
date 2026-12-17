"""A whole server moved to an empty one, and an empty one set up (phase 17 of dev/HARBOR.md).

An empty server is one in Servers with no Harbor, no admin and no sites: a new VM booted from a cloud-init template,
with an internal address and Harbor's key. Its card offers Set up:

  New        harbor servers setup NAME: Harbor installed there, the server made ready for sites, its admin site
             added (its binding, HTTPS, first user; the password in VNS_ADMIN_PASSWORD), and on a master made a member.
  Migrate    harbor servers move NAME start --from SOURCE: what Harbor has on SOURCE copied to NAME while SOURCE runs
             on. NAME is kept in standby: nothing of it runs (no site, no SQL Server, no cron), so no job runs twice.
             harbor servers move NAME sync copies what changed since, as often as wanted.
             harbor servers move NAME finish: SOURCE's sites, SQL Server and jobs stopped, the last copy made (the
             databases too), SOURCE's SSH host keys put on NAME, and its services turned on there as they were on
             SOURCE, to start at NAME's next boot. Then SOURCE is shut down by hand, NAME given its address and name
             (Proxmox: Cloud-Init) and restarted: it is SOURCE now, and NAME's entry here is removed (no SSH: the server
             it named is SOURCE now). Through Proxmox, harbor servers move NAME switch does that part; where SOURCE is
             the server Harbor runs on, NAME waits until SOURCE is shut down and then restarts by itself. harbor servers move NAME cancel starts SOURCE's services again.

The copy goes straight from SOURCE to NAME (rsync over SSH with SOURCE's Harbor key, put on NAME for it), and is made
by name: a user or group is made on NAME first where it is missing, so files keep their owners where the numbers
differ. Harbor's own go (sites, state, secrets, Apache, certificates, .NET, the units of its sites, its jobs), the data
of the services it runs (SQL Server, PostgreSQL, Samba), and what else was put on the server by hand: all in /opt, /srv,
/usr/local, /root and folders of its own in /, every unit and job, and the files the units name. Not the system, which
NAME has of its own (its kernel, network, cloud-init), nor what a package put there. What is not copied though it runs
on SOURCE (a disk mounted, a package's service Harbor does not know) is said, and finish stops nothing while a unit
would lack what it names on NAME. The packages SOURCE has are installed on NAME first, the database engines at the same
version, so their data is read as it was written.

A mail server (mailcow, no Harbor) is moved the same way: harbor/server/mail_move.py has what is mailcow's own.

  /var/lib/harbor/moves.json        (here) {target: {from, state, started, synced, finished}}; state is copying,
                                    copied (standby), finishing, finished
  /var/lib/harbor-move/             (on both, outside what is copied) standby on NAME; what was stopped on SOURCE
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import re
import shlex
import time

from harbor.core.system import CommandFailed, Stop
from harbor.state.store import read_json, write_json

MOVES = "/var/lib/harbor/moves.json"
WORK = "/var/lib/harbor-move"
THIS = "this"

# Folders that are Harbor's (or of what it runs) as a whole: mirrored, so what is gone on the source goes on the target
TREES = ("/var/www", "/var/lib/harbor", "/etc/harbor", "/opt/harbor", "/etc/apache2", "/etc/acmesh", "/etc/ssl/data",
	"/var/lib/vns", "/var/lib/vns-roots", "/var/lib/vns-managed", "/var/lib/vns-build", "/var/lib/vns-incoming", "/etc/vns",
	"/vns", "/usr/lib/dotnet", "/home", "/root/.acme.sh", "/etc/samba", "/etc/postfix", "/usr/local/bin/.store")
# Single files of Harbor's in folders that are the system's
FILES = ("/usr/local/bin/harbor", "/usr/local/bin/dotnet-outdated", "/usr/local/sbin/harbor-cron-shell", "/usr/local/sbin/harbor-gate", "/usr/bin/dotnet",
	# Installed by its own script, not a package: reaches the Windows servers' shares
	"/usr/bin/rclone",
	"/etc/sysctl.d/90-harbor-threads.conf", "/etc/systemd/system.conf.d/90-harbor-threads.conf", "/etc/dpkg/dpkg.cfg.d/harbor-no-www-html",
	"/etc/profile.d/dotnet.sh", "/etc/profile.d/mssql-tools.sh", "/etc/logrotate.d/vns-harbor-jobs",
	# The NuGet source of the packages that come with Harbor (harbor/install/packages.py)
	"/etc/opt/NuGet/Config/harbor.config",
	"/var/spool/cron/crontabs/root", "/etc/apt/apt.conf.d/20auto-upgrades", "/etc/apt/apt.conf.d/50unattended-upgrades",
	"/etc/ssh/sshd_config.d/01-harbor-root-login.conf", "/etc/ssh/sshd_config.d/harbor-sftp.conf",
	"/etc/postgresql-common/createcluster.conf",
	# Its time zone: cron runs the jobs at the hours it did, and the sites keep their time (a cloud image is in UTC)
	"/etc/localtime", "/etc/timezone")
# Folders added to on the target, never mirrored
KEPT = ("/home", "/root")
# Left out of /root: its SSH is merged by finish, acme.sh is copied on its own, and a cache is made again
EXCLUDES = ("/root/.ssh", "/root/.acme.sh", "/root/.cache")
# The data of the database engines and of Samba: copied only while they are stopped, by finish
DATA = ("/var/opt/mssql", "/var/opt/postgresql", "/var/lib/postgresql", "/etc/postgresql", "/var/lib/samba")
# The services of the packages Harbor runs: stopped on the target until finish, then as they were on the source
SERVICES = ("cron", "apache2", "mssql-server", "postgresql", "smbd", "nmbd")
# Stopped on the source by finish (with every site's unit), so nothing changes there after the last copy
STOPPED = ("cron", "mssql-server", "postgresql", "smbd", "nmbd")
# The database engines: installed on the target at the version the source has, or the move stops
ENGINES = re.compile(r"mssql-server|postgresql-\d+")
# cloud-init makes new SSH host keys whenever a VM's Cloud-Init settings change (it takes it for a new machine): Harbor,
# which knows each server by its host key, would then be refused. Written on a server Harbor makes or moves to
KEEP_HOST_KEYS = ("[ -d /etc/cloud/cloud.cfg.d ] && printf '%s\\n' '# Made by Harbor: this server keeps its SSH host keys when its "
	"Cloud-Init settings change, so Harbor and the other servers still know it' 'ssh_deletekeys: false' 'ssh_genkeytypes: []' "
	"> /etc/cloud/cloud.cfg.d/99-harbor-host-keys.cfg; true")
# rsync: some files vanished while copying (a site writes its logs): the copy is still good
VANISHED = 24
# The system's own units and packages: the target has its own (a VM's kernel, network and cloud-init, where the source
# may be a container), and they are never copied, stopped or installed by a move
SYSTEM_UNITS = r"(ssh|sshd|systemd-|dbus|getty|serial-getty|console-getty|container-getty|cloud-|qemu-guest-agent|networkd|chrony|syslog|rsyslog|ctrl-alt-del|sys-)"
SYSTEM_PACKAGES = re.compile(r"linux-.*|grub.*|shim.*|cloud-.*|qemu-guest-agent|lxc.*|lxcfs|systemd.*|netplan.*|dhcpcd.*|isc-dhcp-.*"
	r"|.*-from-uutils|gnu-coreutils|coreutils|sudo(-rs)?|ubuntu-.*|openssh-.*|ssh|init|init-system-helpers|udev|libc.*|base-.*")

# Services a server has running that need no word when the new one does not: a move copies their settings, or they are
# the hardware's or the session's
KNOWN_SERVICES = re.compile(r"postfix|postgresql|user|harbor-.*|ModemManager|multipathd|udisks2|polkit|snapd|unattended-upgrades|packagekit|fwupd|upower"
	r"|accounts-daemon|iscsid|open-vm-tools|vgauth|thermald|irqbalance|rpcbind|containerd")

# What a server tells about itself for a move: read there with its own python3, sent back as JSON
FACTS = r'''
import glob, json, os, re, subprocess, sys
given = json.loads(sys.argv[1])
found = {}
try:
	release = dict(line.rstrip("\n").split("=", 1) for line in open("/etc/os-release") if "=" in line)
	found["os_id"] = release.get("ID", "").strip('"')
	found["version_id"] = release.get("VERSION_ID", "").strip('"')
except OSError:
	found["os_id"] = found["version_id"] = ""
# Which machine it is: a move to itself (the target answering at the source's address) is told from this
try:
	found["machine_id"] = open("/etc/machine-id").read().strip()
except OSError:
	found["machine_id"] = ""
stat = os.statvfs("/")
found["free"] = stat.f_bavail * stat.f_frsize
found["cloud_init"] = os.path.isdir("/etc/cloud")
found["mailcow"] = os.path.isfile("/opt/mailcow-dockerized/mailcow.conf")
found["has_harbor"] = os.path.exists("/opt/harbor/current")
try:
	running = subprocess.run(["systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain"], capture_output=True, text=True, timeout=60).stdout
	found["running"] = [line.split()[0] for line in running.splitlines() if line.split()]
except (OSError, subprocess.SubprocessError):
	found["running"] = []
if given.get("inventory"):
	def output(*argv):
		try:
			return subprocess.run(argv, capture_output=True, text=True, timeout=600).stdout
		except (OSError, subprocess.SubprocessError):
			return ""
	manual = output("apt-mark", "showmanual").split()
	versions = {}
	for line in output("dpkg-query", "-W", "-f", "${Package}\t${Version}\t${db:Status-Abbrev}\n").splitlines():
		parts = line.split("\t")
		if len(parts) == 3 and parts[2].startswith("ii"):
			versions[parts[0]] = parts[1]
	found["packages"] = {name: versions[name] for name in manual if name in versions}
	# The engines are kept at their version even when they came in as a dependency
	found["packages"].update({name: version for name, version in versions.items() if re.fullmatch(r"mssql-server|postgresql-\d+", name)})
	sources = sorted(path for path in glob.glob("/etc/apt/sources.list.d/*") if os.path.isfile(path) and os.path.basename(path) != "ubuntu.sources")
	keyrings = set()
	for path in sources:
		try:
			text = open(path).read()
		except OSError:
			continue
		for key in re.findall(r"(?:signed-by=|Signed-By:\s*)(/[^\s\]]+)", text):
			if os.path.isfile(key):
				keyrings.add(key)
	found["apt"] = sources + sorted(keyrings)
	def entries(path):
		try:
			return [line.rstrip("\n").split(":") for line in open(path) if line.strip() and not line.startswith("#")]
		except OSError:
			return []
	found["users"] = [{"name": item[0], "uid": int(item[2]), "gid": int(item[3]), "gecos": item[4], "home": item[5], "shell": item[6]}
		for item in entries("/etc/passwd") if len(item) >= 7 and item[2].isdigit() and item[3].isdigit()]
	found["groups"] = [{"name": item[0], "gid": int(item[2]), "members": [name for name in item[3].split(",") if name]}
		for item in entries("/etc/group") if len(item) >= 4 and item[2].isdigit()]
	found["shadow"] = {item[0]: item[1] for item in entries("/etc/shadow") if len(item) >= 2}
	units = []
	folder = "/etc/systemd/system"
	for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
		path = os.path.join(folder, name)
		# The system's own are the target's (its SSH, network, consoles, cloud-init): never copied or stopped there
		if re.match(given.get("system_units", "^$"), name):
			continue
		if re.fullmatch(r"[A-Za-z0-9@._-]+\.(service|timer|socket|path)", name) and os.path.isfile(path) and not os.path.islink(path):
			units.append(name)
	for name in given.get("services", []):
		if output("systemctl", "cat", name + ".service").strip() and name + ".service" not in units:
			units.append(name + ".service")
	states = output("systemctl", "is-enabled", *units).splitlines() if units else []
	found["units"] = {name: (states[index].strip() if index < len(states) else "") for index, name in enumerate(units)}
	found["dropins"] = [os.path.join(folder, name + ".d") for name in units if os.path.isdir(os.path.join(folder, name + ".d"))]
	found["unit_files"] = [os.path.join(folder, name) for name in units if os.path.isfile(os.path.join(folder, name)) and not os.path.islink(os.path.join(folder, name))]
	found["paths"] = [path for path in given.get("paths", []) if os.path.lexists(path)]
	found["paths"] += sorted(glob.glob("/etc/cron.d/vns-*"))
	# acme.sh keeps each certificate in a folder of its own beside the system's certificates
	found["paths"] += sorted(path for path in glob.glob("/etc/ssl/certs/*") if os.path.isdir(path) and not os.path.islink(path))
	found["data"] = [path for path in given.get("data", []) if os.path.lexists(path)]
	# What was put on the server by hand, which no package brings: programs of its own, their units' files, its jobs
	def unowned(paths):
		"""The paths no package has put there"""
		owned = set()
		for start in range(0, len(paths), 200):
			for line in output("dpkg-query", "-S", *paths[start:start + 200]).splitlines():
				owned.add(line.split(": ", 1)[-1])
		return [path for path in paths if path not in owned]
	def inside(folder):
		return sorted(os.path.join(folder, name) for name in os.listdir(folder)) if os.path.isdir(folder) and not os.path.islink(folder) else []
	def covered(path, by):
		return any(path == item or path.startswith(item.rstrip("/") + "/") for item in by)
	own = [path for path in inside("/opt") if path != "/opt/harbor"] + [path for path in inside("/srv") if path != "/srv/harbor-sftp"]
	for path in inside("/usr/local"):
		own += inside(path) if os.path.basename(path) in ("bin", "etc", "games", "include", "lib", "sbin", "share", "src") else [path]
	own += [path for folder in ("cron.d", "cron.hourly", "cron.daily", "cron.weekly", "cron.monthly") for path in inside("/etc/" + folder)
		if os.path.basename(path) != ".placeholder"]
	own += [path for path in inside("/") if os.path.isdir(path) and not os.path.islink(path) and not re.fullmatch(
		r"/(bin|boot|cdrom|dev|etc|home|lib|lib32|lib64|libx32|lost\+found|media|mnt|opt|proc|root|run|sbin|snap|srv|sys|tmp|usr|var|.*\.usr-is-merged)", path)]
	own = unowned(own) + inside("/var/spool/cron/crontabs") + (["/root"] if os.path.isdir("/root") else [])
	# What each unit names: its program, folder and settings. needs is asked for on the target before anything is stopped
	system_files = r"/(proc|sys|dev|run|tmp|boot|mnt|media)(/.*)?|/etc/(passwd|group|shadow|gshadow|hosts|hostname|machine-id|fstab|crypttab|mtab|resolv\.conf|ld\.so\.cache|netplan|network|systemd|ssh|cloud|ssl|pam\.d)-?(/.*)?"
	needs, named = {}, set()
	for path in found["unit_files"]:
		texts = []
		for file in [path] + sorted(glob.glob(path + ".d/*.conf")):
			try:
				texts.append(open(file).read().replace("\\\n", " "))
			except (OSError, UnicodeDecodeError):
				pass
		rooted = re.search(r"^RootDirectory=\s*/.", "\n".join(texts), re.M)
		for key, value in re.findall(r"^(WorkingDirectory|EnvironmentFile|StateDirectory|Exec[A-Za-z]+)=(.*)$", "\n".join(texts), re.M):
			if key == "StateDirectory":
				words = ["/var/lib/" + word.split(":")[0] for word in value.split()]
			else:
				words = [word.strip("\"'") for word in value.split()]
				words[:1] = [word.lstrip("-@:+!~") for word in words[:1]]
				# --config=/etc/example.conf
				words = [word if word.startswith("/") else word.partition("=")[2] for word in words]
			for index, word in enumerate(words):
				word = os.path.normpath(word) if re.fullmatch(r"/[^%$*?;|<>]+", word) else ""
				# A sandboxed unit's paths are those of its own root
				if not word or word == "/" or rooted or not os.path.exists(word):
					continue
				if key in ("WorkingDirectory", "EnvironmentFile") or key == "ExecStart" and not index:
					needs.setdefault(os.path.basename(path), set()).add(word)
				# And where it leads: the folder behind a link (a DynamicUser's state is in /var/lib/private)
				for item in {word, os.path.realpath(word)}:
					item = re.sub(r"^/(bin|sbin|lib|lib64)/", r"/usr/\1/", item)
					# A link in /usr is a package's alternative, which the new server has of its own
					if not re.fullmatch(system_files, item) and not (item.startswith("/usr/") and os.path.islink(item)):
						named.add(item)
	# In the system's folders the outermost folder that no package has: /etc/example of /etc/example/app.conf
	for path in sorted(named):
		if covered(path, found["paths"] + found["data"] + own + ["/home"]):
			continue
		base = next((item for item in ("/var/lib/", "/var/opt/", "/var/log/", "/var/cache/", "/var/", "/etc/") if path.startswith(item)), "")
		parts = path[len(base):].split("/") if base else []
		steps = [base + "/".join(parts[:index + 1]) for index in range(len(parts))] or [path]
		own += [step for step in unowned(steps) if os.path.lexists(step)][:1]
	found["needs"] = {name: sorted(paths) for name, paths in needs.items()}
	found["own"] = sorted(path for path in set(own) if path not in found["paths"] and path not in found["data"])
	found["paths"] += found["own"]
	# Another disk mounted in what is copied is not read into the new server's
	found["disks"] = []
	try:
		for line in open("/proc/self/mountinfo"):
			point = line.split()[4].replace("\\040", " ")
			if covered(point, found["own"]) or re.match(r"/(mnt|media)/", point):
				found["disks"].append(point)
	except OSError:
		pass
	# SFTP's bind mounts: made again at boot (harbor-sftp-mounts), never copied as the folders they show
	mounts = []
	try:
		for line in open("/proc/self/mountinfo"):
			point = line.split()[4].replace("\\040", " ")
			if point.startswith("/srv/harbor-sftp/"):
				mounts.append(point)
	except OSError:
		pass
	found["mounts"] = mounts + found["disks"]
	if os.path.isdir("/srv/harbor-sftp"):
		found["paths"].append("/srv/harbor-sftp")
	size = 0
	for path in found["paths"] + found["data"]:
		text = output("du", "-sbx", *[f"--exclude={point}" for point in found["mounts"] + given.get("excludes", [])], path).split()
		size += int(text[0]) if text and text[0].isdigit() else 0
	found["size"] = size
	found["admin"] = given.get("admin", "")
	found["host_keys"] = sorted(glob.glob("/etc/ssh/ssh_host_*"))
	# Names of its own in /etc/hosts (the other servers', say, where DNS does not have them): not the system's own lines,
	# nor those Proxmox keeps (its BEGIN PVE block)
	hosts, pve = [], False
	try:
		for line in open("/etc/hosts"):
			text = line.rstrip("\n")
			if "BEGIN PVE" in text:
				pve = True
			if pve:
				pve = "END PVE" not in text
				continue
			parts = text.split("#", 1)[0].split()
			if text.lstrip().startswith("#") and "SERVERS" in text or (parts and not parts[0].startswith(("127.", "::1", "ff02::", "fe00::"))):
				hosts.append(text)
	except OSError:
		pass
	found["hosts"] = hosts
print(json.dumps(found))
'''

# On the target: the users and groups the source has that it does not, by name, with the same number where it is free
USERS = r'''
import json, subprocess, sys
given = json.loads(sys.stdin.read())
def run(*argv):
	return subprocess.run(argv, capture_output=True, text=True)
have_users = {line.split(":")[0]: line.split(":") for line in open("/etc/passwd") if ":" in line}
have_groups = {line.split(":")[0]: line.split(":") for line in open("/etc/group") if ":" in line}
uids = {int(item[2]) for item in have_users.values() if item[2].isdigit()}
gids = {int(item[2]) for item in have_groups.values() if item[2].isdigit()}
made = []
for group in given["groups"]:
	if group["name"] in have_groups:
		continue
	argv = ["groupadd"] + (["--system"] if group["gid"] < 1000 else []) + (["--gid", str(group["gid"])] if group["gid"] not in gids else []) + [group["name"]]
	if run(*argv).returncode == 0:
		made.append("group " + group["name"])
		gids.add(group["gid"])
		have_groups[group["name"]] = [group["name"], "x", str(group["gid"]), ""]
names = {group["gid"]: group["name"] for group in given["groups"]}
for user in given["users"]:
	if user["name"] in have_users:
		continue
	argv = ["useradd", "--no-create-home", "--home-dir", user["home"], "--shell", user["shell"], "--comment", user["gecos"]]
	argv += ["--system"] if user["uid"] < 1000 else []
	argv += ["--uid", str(user["uid"])] if user["uid"] not in uids else []
	group = names.get(user["gid"])
	argv += ["--gid", group] if group and group in have_groups else ["--no-user-group"]
	if run(*argv, user["name"]).returncode == 0:
		made.append("user " + user["name"])
		uids.add(user["uid"])
		password = given["shadow"].get(user["name"], "")
		if password and password not in ("*", "!", "!*", "x"):
			run("usermod", "-p", password, user["name"])
# Each group's members as on the source, where the user is here
have_users = {line.split(":")[0] for line in open("/etc/passwd") if ":" in line}
for group in given["groups"]:
	for member in group["members"]:
		if member in have_users:
			run("gpasswd", "-a", member, group["name"])
print(json.dumps(made))
'''

# On the target: the packages the source has that it lacks, the engines at the source's version
PACKAGES = r'''
import json, os, re, subprocess, sys
given = json.loads(sys.stdin.read())
env = dict(os.environ, DEBIAN_FRONTEND="noninteractive", ACCEPT_EULA="Y")
def run(*argv, check=True):
	result = subprocess.run(argv, capture_output=True, text=True, env=env)
	if check and result.returncode:
		print(json.dumps({"error": " ".join(argv[:3]) + ": " + ((result.stderr or result.stdout).strip().splitlines() or ["failed"])[-1]}))
		sys.exit(0)
	return result
run("apt-get", "update", "-q")
have = {}
for line in run("dpkg-query", "-W", "-f", "${Package}\t${Version}\t${db:Status-Abbrev}\n", check=False).stdout.splitlines():
	parts = line.split("\t")
	if len(parts) == 3 and parts[2].startswith("ii"):
		have[parts[0]] = parts[1]
wanted, missing = [], []
for name, version in sorted(given["packages"].items()):
	engine = re.fullmatch(r"mssql-server|postgresql-\d+", name)
	if name in have and (not engine or have[name] == version):
		continue
	policy = run("apt-cache", "policy", name, check=False).stdout
	if engine:
		if version not in policy:
			missing.append(f"{name} {version}")
			continue
		wanted.append(f"{name}={version}")
	elif re.search(r"Candidate: (?!\(none\))", policy):
		wanted.append(name)
if missing:
	print(json.dumps({"error": "Not to be had here at the version the source runs: " + ", ".join(missing)}))
	sys.exit(0)
if wanted:
	run("apt-get", "install", "-y", "-q", "--allow-downgrades", "-o", "Dpkg::Options::=--force-confold", *wanted)
print(json.dumps({"installed": wanted}))
'''


def moves(system):
	found = read_json(system.path(MOVES))
	return found if isinstance(found, dict) else {}


@contextmanager
def moves_locked(system):
	"""One change to moves.json at a time: several servers may be moved at once"""
	path = system.path(MOVES + ".lock")
	path.parent.mkdir(parents=True, exist_ok=True)
	with open(path, "a") as handle:
		fcntl.flock(handle, fcntl.LOCK_EX)
		try:
			yield
		finally:
			fcntl.flock(handle, fcntl.LOCK_UN)


def remember(system, target, **change):
	with moves_locked(system):
		found = moves(system)
		found[target] = {**found.get(target, {}), **change}
		write_json(system.path(MOVES), found)
		return found[target]


def forget(system, target):
	with moves_locked(system):
		found = moves(system)
		if target in found:
			del found[target]
			write_json(system.path(MOVES), found)


def now():
	return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Side:
	"""A server of the move: one in Servers (over SSH with Harbor's key), or this server itself"""

	def __init__(self, system, name):
		from harbor.server.servers import KEY, KNOWN_HOSTS, server
		self.system = system
		# What it logs in to the target with for the copy: Harbor's key there, or the move's own (use_own_key)
		self.key, self.known_hosts = KEY, KNOWN_HOSTS
		self.name = name
		self.entry = None if name == THIS else server(system, name)
		self.label = (system.output("hostname", check=False) or "this server") if self.entry is None else name

	def use_own_key(self, found):
		"""A server without Harbor copies with a key made for the move"""
		from harbor.server.mail_move import SSH_KEY, SSH_KNOWN
		if found.get("mailcow") and not found.get("has_harbor"):
			self.key, self.known_hosts = SSH_KEY, SSH_KNOWN
			return True
		return False

	def stream(self, command, on_line):
		"""A command there whose output is read as it comes (a copy's progress)"""
		from harbor.server.servers import ssh
		if self.entry is None:
			return self.system.stream("sh", "-c", command, on_line=on_line)
		sudo = "" if self.entry["user"] == "root" else "sudo -n "
		return self.system.stream(*ssh(self.entry), f"{self.entry['user']}@{self.entry['host']}", sudo + command, on_line=on_line)

	def run(self, command, input=None, check=True):
		from harbor.server.servers import remote
		if self.entry is None:
			return self.system.run("sh", "-c", command, input=input, check=check, capture=True)
		return remote(self.system, self.entry, command, input=input, check=check)

	def python(self, code, given):
		"""A script of this module run there with its own python3, its argument as JSON; its last line read as JSON"""
		result = self.run(f"python3 - {shlex.quote(json.dumps(given))}", input=code, check=False)
		return parsed(result, self.label)

	def script(self, code, given):
		"""A script of this module run there with given on its stdin"""
		quoted = shlex.quote(code)
		result = self.run(f"python3 -c {quoted}", input=json.dumps(given), check=False)
		return parsed(result, self.label)


def parsed(result, label):
	if not result.ok:
		lines = (result.stderr or result.stdout).strip().splitlines()
		raise Stop(f"{label} did not answer: {lines[-1] if lines else 'no answer'}")
	try:
		return json.loads(result.stdout.strip().splitlines()[-1])
	except (ValueError, IndexError):
		raise Stop(f"{label} answered something Harbor does not understand.") from None


def empty(found):
	"""A server Harbor can set up or move a server to: it answers, can run Harbor, and has no Harbor, admin or sites"""
	return bool(found.get("reachable") and found.get("compatible") and not found.get("harbor") and not found.get("admin")
		and not found.get("own_sites"))


def target_of(system, name):
	"""The empty server, from Servers: a Linux server logged in to as root (rsync writes there as root)"""
	from harbor.server.servers import server, status
	entry = server(system, name)
	if entry.get("user") != "root":
		raise Stop(f"{name} is logged in to as {entry.get('user')}: a server moved to is logged in to as root.")
	return entry, status(system, name)


def source_key(source):
	"""The source's Harbor key (made the first time), which logs in to the target for the copy"""
	from harbor.server.master import KEY_OF
	from harbor.server.servers import key
	if source.entry is None:
		return key(source.system)
	result = source.run(KEY_OF, check=False)
	lines = (result.stdout or "").strip().splitlines()
	if not result.ok or not lines or not lines[-1].startswith("ssh-"):
		raise Stop(f"{source.label}'s Harbor key could not be read: update Harbor there.")
	return lines[-1]


def progress(system):
	"""rsync's --info=progress2 lines (bytes so far, percent, speed) told under the step that runs, once a second at most"""
	said = [0.0]

	def on_line(line):
		match = re.match(r"([\d,.]+)\s+(\d{1,3})%\s+(\S+/s)", line)
		if not match or time.monotonic() - said[0] < 1:
			return
		said[0] = time.monotonic()
		done = int(re.sub(r"[,.]", "", match.group(1))) / 2**30
		system.detail(f"{done:.1f} GB copied · {match.group(2)} % · {re.sub(r'(?<=\d)(?=[kKMGT]?B/s)', ' ', match.group(3))}", int(match.group(2)))
	return on_line


def rsync(source, target_entry, paths, *, mirror=True, excludes=(), extra=(), dest="/", progress_shown=False):
	"""Run on the source: the paths copied to the same place on the target (or into dest), as root, owners by name. With
	progress_shown, how far it has come is told as it copies (the whole list read first, so the percent is of all)"""
	if not paths:
		return
	shell = (f"ssh -p {int(target_entry['port'])} -i {source.key} -o BatchMode=yes -o IdentitiesOnly=yes "
		f"-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={source.known_hosts} -o ConnectTimeout=10 "
		"-o ServerAliveInterval=15 -o ServerAliveCountMax=4")
	argv = ["rsync", "-aHAX", *(["-R"] if dest == "/" else []), "--ignore-missing-args", *(["--delete"] if mirror else []),
		*(["--info=progress2", "--no-inc-recursive"] if progress_shown else []), *extra, *[f"--exclude={item}" for item in excludes], "-e", shell, *paths, f"root@{target_entry['host']}:{dest}"]
	command = " ".join(shlex.quote(item) for item in argv)
	result = source.stream(command, progress(source.system)) if progress_shown else source.run(command, check=False)
	if not result.ok and result.returncode != VANISHED:
		lines = (result.stderr or result.stdout).strip().splitlines()
		raise Stop(f"The copy from {source.label} stopped: {lines[-1] if lines else 'rsync failed'}")


def inventory(source, admin=""):
	found = source.python(FACTS, {"inventory": True, "paths": list(TREES + FILES), "data": list(DATA), "services": list(SERVICES),
		"admin": admin, "system_units": SYSTEM_UNITS, "excludes": list(EXCLUDES)})
	found["packages"] = {name: version for name, version in (found.get("packages") or {}).items()
		if ENGINES.fullmatch(name) or not SYSTEM_PACKAGES.fullmatch(name)}
	if found.get("mailcow"):
		# mailcow's folder is copied by mail_move, with its volumes and their owners' numbers
		from harbor.server import mail_move
		found["paths"] = [path for path in found["paths"] if path not in mail_move.OWN]
		found["mail"] = mail_move.facts(source)
	return found


def stops(mail):
	"""What finish stops on the source, as its steps say it"""
	return "mailcow and the jobs" if mail else "the sites, SQL and jobs"


def standby(target_side, units):
	"""Nothing of it runs on the target until finish: its services and the units copied stopped and not started at boot"""
	names = sorted({*(f"{name}.service" for name in SERVICES), *units})
	script = (f"mkdir -p {WORK} && touch {WORK}/standby; systemctl daemon-reload; "
		+ "".join(f"systemctl disable --now {shlex.quote(name)} >/dev/null 2>&1; " for name in names) + "true")
	target_side.run(script)


def site_units(found):
	"""The units of Harbor's on the source (its sites, its jobs): every unit file copied but the admin's, which keeps
	the admin on the source answering"""
	admin = f"{found.get('admin')}.service" if found.get("admin") else ""
	names = [path.rsplit("/", 1)[-1] for path in found.get("unit_files", [])]
	return [name for name in names if name != admin and name.removesuffix(".service") not in SERVICES]


def copy(system, source, target_entry, found, *, data=False):
	"""Everything of Harbor's from the source to the target; with data the databases' too"""
	paths = [*found["paths"], *found["unit_files"], *found["dropins"], *(found["data"] if data else [])]
	excludes = [*found.get("mounts", []), *EXCLUDES]
	# The homes are added to the target's (a user cloud-init made there keeps theirs), the rest mirrored
	rsync(source, target_entry, [path for path in paths if path not in KEPT], excludes=found.get("mounts", []), progress_shown=True)
	rsync(source, target_entry, [path for path in paths if path in KEPT], mirror=False, excludes=excludes)


def lacking(target_side, found):
	"""What the source's enabled units name (their program, folder, settings) that the target has not, by unit. What is in
	the folders copied is not asked for: the last copy brings it"""
	copied = [path for path in [*found.get("paths", []), *found.get("data", [])] if path not in found.get("mounts", [])]

	def within(path, folders):
		return any(path == folder or path.startswith(folder.rstrip("/") + "/") for folder in folders)
	asked = {name: [path for path in paths if not within(path, copied) or within(path, [*found.get("mounts", []), *EXCLUDES])]
		for name, paths in (found.get("needs") or {}).items() if found.get("units", {}).get(name) == "enabled"}
	every = sorted({path for paths in asked.values() for path in paths})
	if not every:
		return {}
	answer = target_side.run("".join(f"[ -e {shlex.quote(path)} ] || echo {shlex.quote(path)}; " for path in every) + "true", check=False)
	gone = set((answer.stdout or "").splitlines())
	return {name: missing for name, paths in sorted(asked.items()) if (missing := [path for path in paths if path in gone])}


def tell_left_behind(system, label, target_side, found, found_target):
	"""Said at the end of start, while the source still runs: what runs or is mounted there and is not copied"""
	for name, paths in lacking(target_side, found).items():
		system.warn(f"{name} will not start on {target_side.label}, which has no {', '.join(paths)}: put it there before Finish")
	if found.get("disks"):
		system.warn(f"Not copied, as they are disks of their own: {', '.join(found['disks'])}")
	moved = {name.split("@")[0].removesuffix(".service") for name in [*found.get("units", {}), *found_target.get("running", [])]}
	names = {name.split("@")[0].removesuffix(".service") for name in found.get("running", []) if not re.match(SYSTEM_UNITS, name)}
	if found.get("mailcow"):
		names.discard("docker")
	others = sorted(name for name in names - moved if not KNOWN_SERVICES.fullmatch(name))
	if others:
		system.warn(f"Running on {label}, from packages Harbor does not know: {', '.join(others)}. Their settings and data are not copied: "
			"move them by hand before Finish")


def start(system, target, source_name):
	"""harbor servers move TARGET start --from SOURCE: the target set up and given a copy of the source, in standby"""
	from harbor.server import mail_move
	from harbor.server.servers import status
	if target == source_name:
		raise Stop("A server is not moved to itself.")
	entry, found = target_of(system, target)
	known = moves(system).get(target)
	if known and known.get("from") != source_name:
		raise Stop(f"{target} is being given {known['from']} already: cancel that first.")
	if known and known.get("state") in ("finishing", "finished"):
		raise Stop(f"{target} has taken over from {known['from']}: remove it here, it is {known['from']} now.")
	if not known and not empty(found):
		raise Stop(f"{target} is not empty: a server is moved only to one without Harbor, an admin or sites.")
	source = Side(system, source_name)
	there = status(system, source_name) if source.entry is not None else {"reachable": True, "harbor": True}
	if not there.get("reachable"):
		raise Stop(f"{source.label} does not answer.")
	mail = bool(there.get("mailcow"))
	if not there.get("harbor") and not mail:
		raise Stop(f"{source.label} runs neither Harbor nor mailcow: only such a server is moved this way.")
	target_side = Side(system, target)
	system.plan([f"Check {source.label} and {target}", f"Let {source.label} reach {target}", f"Install {source.label}'s packages on {target}",
		f"Make {source.label}'s users on {target}", f"Copy Harbor, the sites and the rest to {target}" if there.get("harbor") else f"Copy what is on {source.label} to {target}",
		*([f"Copy mailcow and its mailboxes to {target}"] if mail else []), f"Keep {target} in standby"])
	system.step(f"Check {source.label} and {target}")
	found_source = inventory(source, admin_of(system, source, there))
	found_target = target_side.python(FACTS, {})
	not_itself(source, found_source, target, found_target)
	problems = []
	if (found_source.get("os_id"), found_source.get("version_id")) != (found_target.get("os_id"), found_target.get("version_id")):
		problems.append(f"{target} runs {found_target.get('os_id')} {found_target.get('version_id')}, {source.label} "
			f"{found_source.get('os_id')} {found_source.get('version_id')}: the same release is needed")
	need = int(found_source.get("size", 0) * 1.1)
	if found_source.get("mail"):
		need += int(found_source["mail"]["size"] * 1.1) + mail_move.IMAGES
	if found_target.get("free", 0) < need:
		problems.append(f"{target} has {found_target.get('free', 0) // 2**30} GB free, {need // 2**30 + 1} GB is needed")
	if problems:
		raise Stop("; ".join(problems) + ".")
	remember(system, target, **{"from": source_name, "state": "copying", "started": known.get("started") if known else now(), **({"mailcow": True} if mail else {})})
	system.step(f"Let {source.label} reach {target}")
	public = mail_move.move_key(source) if source.use_own_key(found_source) else source_key(source)
	put = ("umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
		f"(grep -qxF {shlex.quote(public)} ~/.ssh/authorized_keys || echo {shlex.quote(public)} >> ~/.ssh/authorized_keys); "
		"command -v rsync >/dev/null || env DEBIAN_FRONTEND=noninteractive apt-get install -y -q rsync; " + KEEP_HOST_KEYS)
	target_side.run(put)
	system.step(f"Install {source.label}'s packages on {target}")
	# Its package sources first (Microsoft's, say), then what the source has that the target lacks
	rsync(source, entry, found_source.get("apt", []), mirror=False)
	installed = target_side.script(PACKAGES, {"packages": found_source.get("packages", {})})
	if installed.get("error"):
		raise Stop(f"{target}: {installed['error']}")
	system.step(f"Make {source.label}'s users on {target}")
	target_side.script(USERS, {key: found_source.get(key) for key in ("users", "groups", "shadow")})
	system.step(f"Copy Harbor, the sites and the rest to {target}" if there.get("harbor") else f"Copy what is on {source.label} to {target}")
	copy(system, source, entry, found_source)
	if found_source.get("mail"):
		system.step(f"Copy mailcow and its mailboxes to {target}")
		mail_move.copy_ready(source, target_side, entry, found_source["mail"])
	system.step(f"Keep {target} in standby")
	standby(target_side, list(found_source.get("units", {})))
	tell_left_behind(system, source.label, target_side, found_source, found_target)
	if found_source.get("mail"):
		mail_move.tell(system, source, found_source["mail"])
	remember(system, target, state="copied", synced=now())
	system.say(f"{target} has a copy of {source.label}, in standby: nothing runs there yet. Sync copies what changed; "
		f"Finish stops {source.label} and makes the last copy.")


def not_itself(source, found_source, target, found_target):
	"""Stop when the source is the target itself: the target answers at the source's address (it was given it too soon)"""
	mine, theirs = found_source.get("machine_id"), found_target.get("machine_id")
	if mine and mine == theirs:
		raise Stop(f"{source.label} at {source.entry['host'] if source.entry else 'this server'} is {target} itself: {target} has been given its "
			f"address already. Give {target} its own address back and start {source.label} again first.")


def apache_starts(target_side):
	"""Stop when Apache on the target does not take the configs it was given (a file they name is missing there, say): it
	is found while the source still serves the sites"""
	result = target_side.run("if command -v apache2ctl >/dev/null; then apache2ctl configtest 2>&1; fi", check=False)
	if not result.ok:
		lines = [line for line in (result.stdout or result.stderr or "").strip().splitlines() if not line.startswith("AH00558")]
		raise Stop(f"Apache would not start on {target_side.label}: {' '.join(lines[-2:]) or 'its configs are refused'}")


def known_move(system, target):
	found = moves(system).get(target)
	if not found:
		raise Stop(f"{target} is not being given another server: start with Migrate.")
	return found


def sync(system, target):
	"""harbor servers move TARGET sync: what changed on the source copied again, the target still in standby"""
	move = known_move(system, target)
	if move.get("state") not in ("copied", "copying"):
		raise Stop(f"{target} has taken over from {move['from']} already.")
	entry, _ = target_of(system, target)
	source = Side(system, move["from"])
	target_side = Side(system, target)
	system.plan([f"Read {source.label}", f"Copy what changed to {target}", f"Keep {target} in standby"])
	system.step(f"Read {source.label}")
	found = inventory(source, admin_of(system, source))
	not_itself(source, found, target, target_side.python(FACTS, {}))
	system.step(f"Copy what changed to {target}")
	source.use_own_key(found)
	target_side.script(USERS, {key: found.get(key) for key in ("users", "groups", "shadow")})
	copy(system, source, entry, found)
	if found.get("mail"):
		from harbor.server import mail_move
		mail_move.copy_ready(source, target_side, entry, found["mail"])
	system.step(f"Keep {target} in standby")
	standby(target_side, list(found.get("units", {})))
	remember(system, target, state="copied", synced=now())
	system.say(f"{target} has what changed on {source.label}.")


def admin_of(system, source, there=None):
	"""The source's admin site: its unit is left running there by finish"""
	from harbor.server.servers import here, status
	if source.entry is None:
		return here(system).get("admin", "")
	return (there or status(system, source.name)).get("admin", "")


# On the target, by finish: its services as they were on the source, cloud-init kept from making new host keys at the
# next boot (its address and name change there, which cloud-init takes as a new machine), root's SSH as the source's
TAKE_OVER = r'''
import json, os, subprocess, sys
given = json.loads(sys.stdin.read())
def run(*argv):
	return subprocess.run(argv, capture_output=True, text=True)
run("systemctl", "daemon-reload")
# The certificate authorities in /usr/local/share/ca-certificates are trusted once they are in the system's list
run("update-ca-certificates")
for name, state in sorted(given["units"].items()):
	if state == "enabled":
		run("systemctl", "enable", name)
	elif state in ("disabled", "masked"):
		run("systemctl", "disable", name)
if os.path.isdir("/etc/cloud/cloud.cfg.d"):
	with open("/etc/cloud/cloud.cfg.d/99-harbor-host-keys.cfg", "w") as stream:
		stream.write("# Made by Harbor: this server keeps its SSH host keys when its Cloud-Init settings change (it took over another's)\nssh_deletekeys: false\nssh_genkeytypes: []\n")
# Root's keys and known hosts: the source's added to the target's (Proxmox's keys stay)
folder = "/root/.ssh"
os.makedirs(folder, mode=0o700, exist_ok=True)
for name in ("authorized_keys", "known_hosts"):
	moved = os.path.join(given["work"], "root-ssh", name)
	if not os.path.isfile(moved):
		continue
	path = os.path.join(folder, name)
	have = open(path).read().splitlines() if os.path.isfile(path) else []
	lines = have + [line for line in open(moved).read().splitlines() if line.strip() and line not in have]
	with open(path, "w") as stream:
		stream.write("\n".join(lines) + "\n")
	os.chmod(path, 0o600)
for name in os.listdir(os.path.join(given["work"], "root-ssh")) if os.path.isdir(os.path.join(given["work"], "root-ssh")) else []:
	path = os.path.join(folder, name)
	if name not in ("authorized_keys", "known_hosts") and not os.path.exists(path):
		os.rename(os.path.join(given["work"], "root-ssh", name), path)
# The source's own names in /etc/hosts, where the target lacks them: in the file, and in cloud-init's template of it,
# which it is written from at every boot
for path in ("/etc/hosts", "/etc/cloud/templates/hosts.debian.tmpl"):
	if not given.get("hosts") or not os.path.isfile(path):
		continue
	have = open(path).read()
	missing = [line for line in given["hosts"] if line.strip() and line not in have.splitlines()]
	if missing:
		with open(path, "a") as stream:
			stream.write(("" if have.endswith("\n") else "\n") + "\n".join(missing) + "\n")
try:
	os.unlink(os.path.join(given["work"], "standby"))
except OSError:
	pass
print(json.dumps({"ok": True}))
'''


def finish(system, target):
	"""harbor servers move TARGET finish: the source stopped, the last copy made, the target made to take over at its
	next boot"""
	move = known_move(system, target)
	if move.get("state") == "finished":
		raise Stop(f"{target} has taken over from {move['from']} already: shut {move['from']} down, give {target} its address and name, and restart it.")
	if move.get("state") not in ("copied", "finishing"):
		raise Stop(f"{target} has no full copy of {move['from']} yet: run Migrate again.")
	entry, _ = target_of(system, target)
	source = Side(system, move["from"])
	target_side = Side(system, target)
	from harbor.server import mail_move
	mail = bool(move.get("mailcow"))
	system.plan([f"Read {source.label}", *([f"Copy what changed in mailcow to {target}"] if mail else []), f"Stop {stops(mail)} on {source.label}", f"Make the last copy to {target}",
		f"Turn on {source.label}'s services on {target}", f"Give {target} {source.label}'s host keys"])
	system.step(f"Read {source.label}")
	found = inventory(source, admin_of(system, source))
	not_itself(source, found, target, target_side.python(FACTS, {}))
	apache_starts(target_side)
	missing = lacking(target_side, found)
	if missing:
		raise Stop(f"Nothing is stopped: {target} lacks what runs on {source.label}: "
			+ "; ".join(f"{name} needs {', '.join(paths)}" for name, paths in missing.items())
			+ f". Put it on {target}, or disable the service on {source.label} if it is not used, and Finish again.")
	source.use_own_key(found)
	if found.get("mail"):
		if mail:
			system.step(f"Copy what changed in mailcow to {target}")
		# While it still runs, so that little is left for when it is stopped. Found stopped by a Finish that did not end: as it ran
		ran = found["mail"]["running"] or move.get("containers") or []
		address = mail_move.address_of(system, source)
		mail_move.copy_ready(source, target_side, entry, found["mail"])
		remember(system, target, containers=ran)
	system.step(f"Stop {stops(mail)} on {source.label}")
	names = [*site_units(found), *(f"{name}.service" for name in STOPPED if f"{name}.service" in found.get("units", {}))]
	# What an earlier Finish that did not end stopped stays noted: it is not running now, and Cancel starts it too
	stop = (f"mkdir -p {WORK}; touch {WORK}/stopped; "
		+ "".join(f"if systemctl is-active --quiet {shlex.quote(name)}; then grep -qxF {shlex.quote(name)} {WORK}/stopped || echo {shlex.quote(name)} >> {WORK}/stopped; "
			f"systemctl stop {shlex.quote(name)}; fi; " for name in names) + f"cat {WORK}/stopped")
	stopped = (source.run(stop).stdout or "").split()
	# What ran there and must run on the target: what was stopped here, and the admin, which runs on
	running = sorted({*stopped, *([f"{found['admin']}.service"] if found.get("admin") else [])})
	# Here it is finished before the last copy, so a master moved this way knows on the target that it is done
	remember(system, target, state="finished", finished=now(), running=running)
	try:
		if found.get("mail"):
			mail_move.stop(source)
		system.step(f"Make the last copy to {target}")
		copy(system, source, entry, found, data=True)
		if found.get("mail"):
			mail_move.copy(source, entry, found["mail"])
		# Root's keys and known hosts beside the target's own, merged there next
		target_side.run(f"rm -rf {WORK}/root-ssh && mkdir -p -m 700 {WORK}/root-ssh")
		rsync(source, entry, ["/root/.ssh/"], mirror=False, dest=f"{WORK}/root-ssh/")
	except Stop:
		# The source's services stay stopped: the card says so, with Finish again and Cancel move
		remember(system, target, state="copied", halfway=True)
		raise
	system.step(f"Turn on {source.label}'s services on {target}")
	# Health's open alerts were the old server's (its swap, its disks): the new one's own first sample says what is wrong
	# there. Its history is kept, as the server's
	target_side.run("rm -f /var/lib/harbor/health/alerts.json", check=False)
	target_side.script(TAKE_OVER, {"units": found.get("units", {}), "work": WORK, "hosts": found.get("hosts", [])})
	if found.get("mail"):
		mail_move.start_at_boot(target_side, address)
	# The last thing done there: after it the target is known by the source's host keys, not its own
	system.step(f"Give {target} {source.label}'s host keys")
	rsync(source, entry, found.get("host_keys", []), mirror=False)
	address = source.entry["host"] if source.entry else (system.output("hostname", "-I", check=False).split() or [""])[0]
	system.say(f"{target} takes over at its next boot. Shut {source.label} down, give {target} its address ({address}) and "
		f"name ({source.label}), restart it, and remove {target} here: it is {source.label} now.")


def switch(system, target):
	"""harbor servers move TARGET switch: after Finish, through Proxmox, the old server shut down (and kept from starting
	at its node's boot), the new one given its address and name and restarted, waited for until it answers there as the
	old one, its services checked, and its own name taken out of Servers: it is the old server now"""
	from harbor.server import proxmox
	from harbor.server.servers import SERVERS, forget_host_key, remote, servers
	move = known_move(system, target)
	if move.get("state") != "finished":
		raise Stop(f"{target} has not taken over yet: Finish first.")
	settings = proxmox.load(system.path(str(proxmox.SETTINGS)))
	if not settings:
		raise Stop("No Proxmox cluster is connected (Servers, Proxmox): switch over by hand.")
	entry, _ = target_of(system, target)
	source = Side(system, move["from"])
	label = source.label
	if source.entry is None:
		hand_over(system, target, entry, label, settings)
		return
	system.plan([f"Find {label} and {target} in Proxmox", f"Shut {label} down", f"Give {target} {label}'s address and name",
		f"Wait for {target} to answer as {label}", f"Check the services on {label}",
		*([f"Wait for mailcow on {label}"] if move.get("mailcow") else []), f"Take {target} out of Servers"])
	system.step(f"Find {label} and {target} in Proxmox")
	try:
		old = proxmox.find_guest(settings, source.entry["host"])
		new = proxmox.find_guest(settings, entry["host"])
	except proxmox.ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	if not old or not new:
		missing = [name for name, found in ((label, old), (target, new)) if not found]
		raise Stop(f"Proxmox gives no VM or container the address of {' or '.join(missing)}: switch over in Proxmox by hand.")
	if new["kind"] != "qemu":
		raise Stop(f"{target} is a container: only a VM is given an address with cloud-init.")
	machine = Side(system, target).python(FACTS, {}).get("machine_id", "")
	# No network in its initrd (a VM made before New VM did this): it takes the address at its restart, not at a second one
	remote(system, entry, proxmox.NO_INITRD_NETWORK, check=False)
	try:
		system.step(f"Shut {label} down")
		proxmox.shut_down(settings, old, sleep=system.sleep)
		system.step(f"Give {target} {label}'s address and name")
		proxmox.take_over(settings, new, label if proxmox.NAME.fullmatch(label) else new["name"], old["address"], old["gateway"] or new["gateway"],
			sleep=system.sleep)
	except proxmox.ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	system.step(f"Wait for {target} to answer as {label}")
	for _ in range(60):
		answer = remote(system, source.entry, "test -f /var/lib/cloud/instance/boot-finished && cat /etc/machine-id", check=False)
		if answer.ok and answer.stdout.strip() == machine:
			break
		system.sleep(5)
	else:
		raise Stop(f"{target} did not answer at {old['address'].split('/')[0]} as {label} within 5 minutes: look at its console in Proxmox. "
			f"{label} ({old['kind']} {old['vmid']}) is shut down, and can be started again there.")
	system.step(f"Check the services on {label}")
	# What can be wrong, and only that: a unit that failed, or one that ran on the old server (its sites, SQL Server, cron,
	# the admin) and does not here. Not every enabled one that is not running: many only run at boot, or on hardware a VM has not
	running = [name for name in move.get("running") or [] if re.fullmatch(r"[A-Za-z0-9@._:\\-]+", name)]
	check = remote(system, source.entry, "systemctl list-units --state=failed --no-legend --plain | awk '{print \"failed:\" $1}'; "
		+ "".join(f"systemctl is-active --quiet {shlex.quote(name)} || echo {shlex.quote('down:' + name)}; " for name in running) + "true", check=False)
	lines = (check.stdout or "").split()
	failed = sorted(line.removeprefix("failed:") for line in lines if line.startswith("failed:"))
	down = sorted(line.removeprefix("down:") for line in lines if line.startswith("down:"))
	if failed:
		system.warn(f"Failed on {label}: {', '.join(failed)}")
	if down:
		system.warn(f"Not running on {label}, though they ran on the old server: {', '.join(down)}")
	if move.get("mailcow"):
		from harbor.server import mail_move
		system.step(f"Wait for mailcow on {label}")
		mail_move.wait(system, lambda command: remote(system, source.entry, command, check=False), label, move.get("containers") or [])
	system.step(f"Take {target} out of Servers")
	found = servers(system)
	found.pop(target, None)
	write_json(system.path(SERVERS), found)
	forget(system, target)
	forget_host_key(system, entry["host"], entry["port"])
	system.say(f"{label} runs on the VM now ({new['kind']} {new['vmid']} on {new['node']}). The old one ({old['kind']} {old['vmid']} on {old['node']}) is "
		"shut down and does not start with its node: delete it in Proxmox once all is well.")


# Switch over for the server Harbor itself runs on: it cannot shut itself down and go on. All that needs Proxmox is done
# from here while it runs (the new VM may not reach Proxmox: a firewall knows the old address only), and the new VM then
# waits until this server is gone, and restarts by itself with the address and name its cloud-init drive has by then
SWITCH_JOB = f"{WORK}/switch.json"
SWITCH_CODE = f"{WORK}/switch.py"
SWITCH_LOG = f"{WORK}/switch.log"
SWITCH_UNIT = "harbor-switch-over"
# From the last answer here until this server is shut down: so it reaches the page first
SWITCH_PAUSE = 5

# On the new VM: its cloud-init drive read, to know that it has the old server's address before anything is shut down,
# and that the old server is seen from there, so that it is known when it is gone
DRIVE = r'''
import json, os, re, subprocess, sys, tempfile, time
given = json.loads(sys.argv[1])
def read():
	folder = tempfile.mkdtemp()
	try:
		if subprocess.run(["mount", "-o", "ro", "/dev/disk/by-label/cidata", folder], capture_output=True).returncode:
			return ""
		try:
			return open(os.path.join(folder, "network-config")).read()
		finally:
			subprocess.run(["umount", folder], capture_output=True)
	except OSError:
		return ""
	finally:
		os.rmdir(folder)
ready = False
for _ in range(15):
	if re.search(r"(?<![\d.])" + re.escape(given["address"]) + r"(?![\d.])", read()):
		ready = True
		break
	time.sleep(1)
seen = subprocess.run(["ping", "-c", "3", "-W", "1", given["address"]], capture_output=True).returncode == 0
print(json.dumps({"ready": ready, "seen": seen}))
'''

# On the new VM, outside the login that starts it: the old server waited for until it is gone, then the state here (a copy
# of the old one's) made that of the server it is now, and a restart. Not gone within ten minutes: nothing is done
WAIT_AND_RESTART = r'''
import json, os, subprocess, sys, time
given = json.load(open(sys.argv[1]))
def say(text):
	print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)
say(f"Waiting for {given['address']} to be shut down")
gone, deadline = 0, time.monotonic() + 600
while gone < 5:
	if time.monotonic() > deadline:
		say("It was not shut down within ten minutes: nothing is changed here")
		sys.exit(1)
	gone = 0 if subprocess.run(["ping", "-c", "1", "-W", "1", given["address"]], capture_output=True).returncode == 0 else gone + 1
	time.sleep(1)
say("It is gone")
for path in given["state"]:
	try:
		with open(path) as stream:
			found = json.load(stream)
		if found.pop(given["target"], None) is not None:
			with open(path + ".new", "w") as stream:
				stream.write(json.dumps(found, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
			os.chmod(path + ".new", 0o644)
			os.replace(path + ".new", path)
	except (OSError, ValueError, AttributeError) as error:
		say(f"{path}: {error}")
for path in given["known_hosts"]:
	if os.path.isfile(path):
		for host in (given["host"], f"[{given['host']}]:{given['port']}"):
			subprocess.run(["ssh-keygen", "-f", path, "-R", host], capture_output=True)
say(f"Restarting as {given['label']}")
subprocess.run(["systemctl", "reboot"], check=True)
'''


def hand_over(system, target, entry, label, settings):
	"""switch, on the server that is moved: the new VM given this one's address and name (taken at its restart), told to
	wait for this one to be gone, and then this one shut down, by take_over a moment later. Until then the move is kept as
	a Finish that stopped halfway: where this server is started again its sites run on here, and the last copy must be
	made again"""
	import pathlib
	from harbor.server import proxmox
	from harbor.server.servers import KNOWN_HOSTS, ROOT_KNOWN_HOSTS, SERVERS, remote
	system.plan([f"Find {label} and {target} in Proxmox", f"Give {target} {label}'s address and name", f"Let {target} take over"])
	system.step(f"Find {label} and {target} in Proxmox")
	addresses = [item for item in system.output("hostname", "-I", check=False).split() if re.fullmatch(r"\d+(\.\d+){3}", item)]
	try:
		old = next((found for found in (proxmox.find_guest(settings, item) for item in addresses) if found), None)
		new = proxmox.find_guest(settings, entry["host"])
		missing = [name for name, found in ((label, old), (target, new)) if not found]
		if missing:
			raise Stop(f"Proxmox gives no VM or container the address of {' or '.join(missing)}: switch over in Proxmox by hand.")
		if new["kind"] != "qemu":
			raise Stop(f"{target} is a container: only a VM is given an address with cloud-init.")
		for name, guest in ((label, old), (target, new)):
			doing = proxmox.locked(settings, guest)
			if doing:
				raise Stop(f"{name} {doing}: switch over when that is done.")
		config = proxmox.call(settings, "GET", f"/nodes/{old['node']}/{old['kind']}/{old['vmid']}/config") or {}
	except proxmox.ProxmoxError as error:
		raise Stop(f"Proxmox: {error}") from None
	address = old["address"].split("/")[0]
	target_side = Side(system, target)
	apache_starts(target_side)
	job = {"old": old, "new": new, "onboot": 1 if str(config.get("onboot") or "0") == "1" else 0}
	system.step(f"Give {target} {label}'s address and name")
	remote(system, entry, proxmox.NO_INITRD_NETWORK, check=False)
	try:
		proxmox.give_place(settings, new, label if proxmox.NAME.fullmatch(label) else new["name"], old["address"], old["gateway"] or new["gateway"])
		drive = target_side.python(DRIVE, {"address": address})
		if not drive.get("ready"):
			raise Stop(f"{target}'s cloud-init drive did not get {label}'s address: switch over in Proxmox by hand.")
		if not drive.get("seen"):
			raise Stop(f"{target} gets no answer to a ping of {address}, so it cannot know when {label} is gone: switch over in Proxmox by hand.")
		system.step(f"Let {target} take over")
		given = {"target": target, "label": label, "address": address, "host": entry["host"], "port": entry["port"],
			"state": [SERVERS, MOVES], "known_hosts": [KNOWN_HOSTS, ROOT_KNOWN_HOSTS]}
		target_side.run(f"mkdir -p {WORK} && cat > {SWITCH_JOB}", input=json.dumps(given))
		target_side.run(f"cat > {SWITCH_CODE}", input=WAIT_AND_RESTART)
		target_side.run(f"systemd-run --quiet --collect --unit={SWITCH_UNIT} -p StandardOutput=append:{SWITCH_LOG} -p StandardError=append:{SWITCH_LOG} "
			f"/usr/bin/python3 {SWITCH_CODE} {SWITCH_JOB}")
		remember(system, target, state="copied", halfway=True, switch=job)
		system.run("systemd-run", "--quiet", "--collect", f"--unit={SWITCH_UNIT}", f"--on-active={SWITCH_PAUSE}", "--timer-property=AccuracySec=1s",
			"/usr/bin/python3", str(pathlib.Path(__file__).resolve().parents[2] / "bin/harbor"), "servers", "move", target, "take-over", capture=True)
	except (Stop, CommandFailed, proxmox.ProxmoxError) as error:
		put_back(system, target, settings, job)
		if isinstance(error, proxmox.ProxmoxError):
			raise Stop(f"Proxmox: {error}") from None
		raise
	system.say(f"{label} is shut down in a few seconds. {target} then restarts with its address and name, and is {label} from then on. "
		f"The old one ({old['kind']} {old['vmid']} on {old['node']}) stays in Proxmox, shut down. What {target} does is in {SWITCH_LOG} there.")


def put_back(system, target, settings, job):
	"""A switch that did not begin undone: the new VM waits no more and has its own address and name, this server starts
	with its node as before, and the move is finished, as it was"""
	from harbor.server import proxmox
	old, new = job["old"], job["new"]
	Side(system, target).run(f"systemctl stop {SWITCH_UNIT}.service 2>/dev/null; true", check=False)
	for step in (lambda: proxmox.give_place(settings, new, new["name"], new["address"], new["gateway"]),
			lambda: proxmox.call(settings, "PUT", f"/nodes/{old['node']}/{old['kind']}/{old['vmid']}/config", {"onboot": job["onboot"]})):
		try:
			step()
		except proxmox.ProxmoxError as error:
			system.warn(f"Not put back in Proxmox: {error}")
	remember(system, target, state="finished", halfway=False, switch=None)


def take_over(system, target):
	"""harbor servers move TARGET take-over: the end of hand_over, run by it a moment later: this server shut down through
	Proxmox, and kept from starting with its node. Proxmox's task goes on without it"""
	from harbor.server import proxmox
	move = known_move(system, target)
	job = move.get("switch")
	if move.get("from") != THIS or not job:
		raise Stop("Switch over runs this itself: it is not run by hand.")
	settings = proxmox.load(system.path(str(proxmox.SETTINGS)))
	old = job["old"]
	path = f"/nodes/{old['node']}/{old['kind']}/{old['vmid']}"
	# Only once: where this server is started again, the move is one whose Finish stopped halfway
	remember(system, target, switch=None)
	try:
		proxmox.call(settings, "PUT", f"{path}/config", {"onboot": 0})
		proxmox.call(settings, "POST", f"{path}/status/shutdown", {"timeout": 120, "forceStop": 1})
	except proxmox.ProxmoxError as error:
		put_back(system, target, settings, job)
		raise Stop(f"Proxmox: {error}") from None


def cancel(system, target):
	"""harbor servers move TARGET cancel: the source's services started again, the target back in standby"""
	move = known_move(system, target)
	source = Side(system, move["from"])
	steps = [f"Start {stops(move.get('mailcow'))} on {source.label} again"]
	system.plan(steps)
	system.step(steps[0])
	source.run(f"if [ -f {WORK}/stopped ]; then while read -r name; do systemctl start \"$name\"; done < {WORK}/stopped; rm -f {WORK}/stopped; fi")
	target_side = Side(system, target)
	if move.get("finished"):
		# Finish turned its services on for the next boot: off again, or its jobs would run on both
		try:
			standby(target_side, move.get("running") or [])
		except (Stop, CommandFailed):
			system.warn(f"{target} does not answer: its services start at its next boot, so do not start it again before it is removed or given another copy")
	if move.get("mailcow"):
		from harbor.server import mail_move
		mail_move.stay_stopped(target_side)
		mail_move.start_again(source)
		mail_move.drop_key(source, target_side)
	forget(system, target)
	system.say(f"{source.label} runs as before. {target} keeps what was copied, in standby; remove it here, or Migrate again.")


def setup(system, name, site, binding, user, https, member, password):
	"""harbor servers setup NAME: an empty server made a Harbor of its own: Harbor installed, the server set up for
	sites, its admin site added, and on a master made a member"""
	from harbor.server import servers as known
	from harbor.server.master import REMOTE_HARBOR, join
	entry, found = target_of(system, name)
	if not empty(found):
		raise Stop(f"{name} is not empty: it has Harbor, an admin or sites already.")
	if not password:
		raise Stop("Give the admin's first password (VNS_ADMIN_PASSWORD).")
	side = Side(system, name)
	system.plan([f"Set up {name} for sites", f"Add the admin site {binding} on {name}"])
	# Harbor there, not yet brought up to it: the server has no Apache before harbor server init, which sets up what that
	# would (Apache's ServerName, TLS policy and Harbor's configs)
	known.install(system, name, after_update=False)
	system.step(f"Set up {name} for sites")
	side.run(f"{REMOTE_HARBOR} server init")
	system.step(f"Add the admin site {binding} on {name}")
	command = (f"VNS_ADMIN_PASSWORD=\"$(cat)\" {REMOTE_HARBOR} admin install {shlex.quote(site or binding)} {shlex.quote(binding)} "
		f"{shlex.quote(user)} {'y' if https else 'n'}")
	side.run(command, input=password)
	if member:
		join(system, name)
	system.say(f"{name} runs Harbor with its admin at {'https' if https else 'http'}://{binding}.")

