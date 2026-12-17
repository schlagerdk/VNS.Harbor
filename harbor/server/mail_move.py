"""mailcow in a server's move (harbor/server/server_move.py): what the copy of a server does not take along by itself.

mailcow is /opt/mailcow-dockerized and its Docker volumes (the mailboxes, the database, the queue, the keys). Both are
copied with their owners' numbers, which are the containers' own: by name, as the rest of a server is copied, they would
become another user's where the two servers' numbers differ. On the new server the volumes and images are made ready but
no container is, so nothing of mailcow runs there until Finish: the last copy is then made with mailcow stopped on the
old server, and the new one starts it once, when it has the old one's address (harbor-mailcow-start.service).
"""
import json
import shlex

from harbor.core.system import Stop
from harbor.server.mail_server import MAILCOW

WORK = "/var/lib/harbor-move"
STOPPED = f"{WORK}/mailcow-stopped"
START = f"{WORK}/mailcow-start.sh"
UNIT = "harbor-mailcow-start.service"
# Copied by this module, or Docker's own, which the new server has
OWN = (MAILCOW, "/opt/containerd")
# Room for mailcow's images, which are fetched on the new server and not copied
IMAGES = 6 * 2**30

# On the old server: mailcow's volumes as its compose file names them, what runs, and what is kept outside of both
FACTS = r'''
import json, os, subprocess, sys
given = json.loads(sys.argv[1])
os.chdir(given["folder"])
def output(*argv):
	result = subprocess.run(argv, capture_output=True, text=True, timeout=600)
	if result.returncode:
		print(json.dumps({"error": ((result.stderr or result.stdout).strip().splitlines() or ["failed"])[-1]}))
		sys.exit(0)
	return result.stdout
config = json.loads(output("docker", "compose", "config", "--format", "json"))
names = {item["name"] for item in (config.get("volumes") or {}).values()}
have = set(output("docker", "volume", "ls", "-q").split())
volumes, size = [], 0
for item in json.loads(output("docker", "volume", "inspect", *sorted(names & have))) if names & have else []:
	volumes.append({"name": item["Name"], "path": item["Mountpoint"], "driver": item["Driver"], "options": item.get("Options") or {},
		# Not the hash of its settings: a Compose of another version counts it differently, and would ask to make it anew
		"labels": {key: value for key, value in (item.get("Labels") or {}).items() if key != "com.docker.compose.config-hash"}})
for path in [given["folder"]] + [item["path"] for item in volumes]:
	text = subprocess.run(["du", "-sbx", path], capture_output=True, text=True).stdout.split()
	size += int(text[0]) if text and text[0].isdigit() else 0
outside = set()
for service in (config.get("services") or {}).values():
	for item in service.get("volumes") or []:
		path = item.get("source", "")
		if item.get("type") == "bind" and not (path + "/").startswith(given["folder"] + "/") and not path.startswith(("/var/run/", "/run/", "/lib/", "/usr/lib/", "/etc/localtime", "/etc/timezone", "/dev", "/proc", "/sys")):
			outside.add(path)
others = [line.split("\t")[0] for line in output("docker", "ps", "--format", '{{.Names}}\t{{.Label "com.docker.compose.project"}}').splitlines()
	if line.split("\t")[1:] != [config.get("name", "")]]
print(json.dumps({"volumes": volumes, "size": size, "outside": sorted(outside), "others": sorted(others),
	"running": sorted(output("docker", "compose", "ps", "--services", "--status", "running").split())}))
'''

# On the new server: each volume there, empty until it is copied, at the same place as on the old one
VOLUMES = r'''
import json, subprocess, sys
given = json.loads(sys.stdin.read())
def run(*argv):
	return subprocess.run(argv, capture_output=True, text=True)
error = ""
for item in given["volumes"]:
	if run("docker", "volume", "inspect", item["name"]).returncode:
		made = run("docker", "volume", "create", *[part for key, value in sorted(item["labels"].items()) for part in ("--label", f"{key}={value}")], item["name"])
		if made.returncode:
			error = made.stderr.strip() or "a volume could not be made"
			break
	path = run("docker", "volume", "inspect", "-f", "{{.Mountpoint}}", item["name"]).stdout.strip()
	if path != item["path"]:
		error = f"Docker keeps {item['name']} in {path}, not in {item['path']} as on the old server"
		break
print(json.dumps({"error": error}))
'''


def facts(source):
	"""mailcow on the old server; a Stop where its volumes are not plain folders that can be copied"""
	found = source.python(FACTS, {"folder": MAILCOW})
	if found.get("error"):
		raise Stop(f"mailcow on {source.label} could not be read: {found['error']}")
	if not found.get("volumes"):
		raise Stop(f"mailcow on {source.label} has no volumes: there is nothing to move.")
	odd = [item["name"] for item in found["volumes"] if item["driver"] != "local" or item["options"]]
	if odd:
		raise Stop(f"mailcow on {source.label} keeps {', '.join(odd)} on a disk or share of its own: that is not copied by a move.")
	return found


def copy(source, entry, found):
	"""mailcow's folder and volumes copied as they are, the owners by number"""
	from harbor.server.server_move import rsync
	rsync(source, entry, [MAILCOW, *(item["path"] for item in found["volumes"])], extra=("--numeric-ids",), progress_shown=True)


def copy_ready(source, target, entry, found):
	"""While mailcow runs on the old server: the new one given its volumes, a copy of all, and the images, no container.
	The database copied now is not whole: the last copy, with mailcow stopped, makes it so"""
	made = target.script(VOLUMES, {"volumes": found["volumes"]})
	if made.get("error"):
		raise Stop(f"{target.label}: {made['error']}")
	copy(source, entry, found)
	result = target.run(f"cd {MAILCOW} && docker compose pull -q 2>&1", check=False)
	if not result.ok:
		lines = (result.stdout or result.stderr or "").strip().splitlines()
		raise Stop(f"mailcow's images could not be fetched on {target.label}: {lines[-1] if lines else 'docker compose pull failed'}")


def tell(system, source, found):
	"""Said at the end of start: what is not copied"""
	if found["outside"]:
		system.warn(f"mailcow on {source.label} also uses {', '.join(found['outside'])}: not copied with mailcow, see that it is on the new server before Finish")
	if found["others"]:
		system.warn(f"Other containers run on {source.label}: {', '.join(found['others'])}. They are not moved")


def stop(source):
	"""mailcow stopped on the old server, and noted there for cancel. A Finish run again keeps the note of the first"""
	result = source.run(f"mkdir -p {WORK} && cd {MAILCOW} && if [ -n \"$(docker compose ps -q --status running)\" ]; then "
		f"docker compose ps --services --status running > {STOPPED} && docker compose stop >/dev/null 2>&1; fi; docker compose ps --services --status running",
		check=False)
	if not result.ok or (result.stdout or "").strip():
		raise Stop(f"mailcow did not stop on {source.label}: Cancel move starts it again.")


def start_again(source):
	"""Cancel: mailcow started on the old server where Finish stopped it"""
	result = source.run(f"if [ -f {STOPPED} ]; then cd {MAILCOW} && docker compose start 2>&1 && rm -f {STOPPED}; fi", check=False)
	if not result.ok:
		lines = (result.stdout or result.stderr or "").strip().splitlines()
		raise Stop(f"mailcow did not start on {source.label}: {lines[-1] if lines else 'docker compose start failed'}")


def stay_stopped(target):
	"""The new server no longer starts mailcow at its next boot"""
	target.run(f"systemctl disable {UNIT} >/dev/null 2>&1; rm -f /etc/systemd/system/{UNIT} {START}; systemctl daemon-reload", check=False)


def start_at_boot(target, address):
	"""mailcow started on the new server once it has the old one's address: never before, as its mail would go out from
	the wrong one. Not waited for by the boot; done once, Docker starts it from then on"""
	script = f"""#!/bin/sh
# Made by Harbor: mailcow started the first time on the server it was moved to
for try in $(seq 60); do
	hostname -I | tr ' ' '\\n' | grep -qxF {shlex.quote(address)} && found=yes && break
	sleep 2
done
[ -n "$found" ] || {{ echo "This server has not {address} yet: mailcow is not started"; exit 0; }}
# The key the old server copied with is not let in any more
[ -f /root/.ssh/authorized_keys ] && sed -i '/ {KEY_NAME}$/d' /root/.ssh/authorized_keys
cd {MAILCOW} || exit 1
for try in $(seq 10); do
	if docker compose up -d --quiet-pull; then
		systemctl disable {UNIT}
		exit 0
	fi
	sleep 15
done
exit 1
"""
	unit = f"""[Unit]
Description=mailcow started on the server it was moved to (Harbor)
Wants=network-online.target
After=network-online.target docker.service
Requires=docker.service

[Service]
Type=exec
ExecStart=/bin/sh {START}

[Install]
WantedBy=multi-user.target
"""
	target.run(f"mkdir -p {WORK} && cat > {START}", input=script)
	target.run(f"cat > /etc/systemd/system/{UNIT} && systemctl daemon-reload && systemctl enable {UNIT} >/dev/null 2>&1", input=unit)


def wait(system, run, label, services):
	"""After the switch: waited for until what ran on the old server runs here; said when something does not"""
	missing = sorted(services)
	for _ in range(60):
		answer = run(f"cd {MAILCOW} && docker compose ps --format json")
		states = {}
		for line in (answer.stdout or "").splitlines():
			try:
				item = json.loads(line)
			except ValueError:
				continue
			states[item.get("Service")] = item.get("State") == "running" and item.get("Health") in ("", "healthy", None)
		missing = sorted(name for name in services if not states.get(name))
		if not missing:
			return
		system.sleep(10)
	system.warn(f"Not running on {label} after 10 minutes, though they ran on the old server: {', '.join(missing)}. See docker compose logs in {MAILCOW}")


# A server without Harbor (a mail server) has no key of Harbor's to copy with: one made for the move alone
KEY_NAME = "harbor-move"
SSH_KEY = f"{WORK}/ssh/id_ed25519"
SSH_KNOWN = f"{WORK}/ssh/known_hosts"


def move_key(source):
	result = source.run(f"mkdir -p -m 700 {WORK}/ssh && {{ [ -f {SSH_KEY} ] || ssh-keygen -q -t ed25519 -N '' -C {KEY_NAME} -f {SSH_KEY}; }} && cat {SSH_KEY}.pub "
		"&& { command -v rsync >/dev/null || env DEBIAN_FRONTEND=noninteractive apt-get install -y -q rsync >/dev/null; }", check=False)
	lines = (result.stdout or "").strip().splitlines()
	if not result.ok or not lines or not lines[0].startswith("ssh-"):
		raise Stop(f"No key for the copy could be made on {source.label}.")
	return lines[0]


def drop_key(source, target):
	source.run(f"rm -rf {WORK}/ssh", check=False)
	target.run(f"[ -f ~/.ssh/authorized_keys ] && sed -i '/ {KEY_NAME}$/d' ~/.ssh/authorized_keys; true", check=False)


def address_of(system, source):
	"""The address Harbor reaches the old server at, which the new one gets"""
	import re
	import socket
	if source.entry is None:
		return (system.output("hostname", "-I", check=False).split() or [""])[0]
	found = (source.run("echo ${SSH_CONNECTION}", check=False).stdout or "").split()
	if len(found) == 4 and re.fullmatch(r"[0-9a-fA-F.:]+", found[2]):
		return found[2]
	try:
		return socket.gethostbyname(source.entry["host"])
	except OSError:
		raise Stop(f"{source.label}'s address could not be told.") from None
