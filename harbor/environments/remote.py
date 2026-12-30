"""What the admin does with an environment on another Linux server: its status, start, stop, logs, editing its
service or Apache config, a shell, its files and its config, and its own custom scripts. From remote_site.sh.

What runs on the server is sent word for word as the script sent it. The values sent with it are quoted for any POSIX
shell (the script used bash's printf %q, which the server's bash reads the same).
"""
import os
from pathlib import Path
import re
import shlex

from harbor.core.names import normalize_site_name, service_name
from harbor.core.system import Stop
from harbor.environments import settings
from harbor.core.paths import LIB
from harbor.sites.actions import site_named

HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
USER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")

STATUS = r'''set -euo pipefail
python3 - <<'PY'
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
site = os.environ["SITE"]
unit = os.environ["UNIT"]
service = Path("/etc/systemd/system", unit + ".service")
conf = Path("/etc/apache2/sites-available", site + ".conf")
text = conf.read_text() if conf.is_file() else ""
service_text = service.read_text() if service.is_file() else ""
state = subprocess.run(["systemctl", "is-active", unit + ".service"], capture_output=True, text=True)
if state.returncode not in (0, 3, 4):
    raise RuntimeError(state.stderr or "Could not read remote service status")
secure = bool(re.search(r"<VirtualHost\s+[^>]*:443>", text))
certificate = re.search(r'^\s*SSLCertificateFile\s+"?([^"\s]+)', text, re.M)
environment = ""
variables = {}
if service.is_file():
    settings = subprocess.run(["systemctl", "show", unit + ".service", "--property=Environment", "--value"],
                              capture_output=True, text=True, check=True)
    variables = dict(item.split("=", 1) for item in shlex.split(settings.stdout) if "=" in item)
    environment = variables.get("DOTNET_ENVIRONMENT") or variables.get("ASPNETCORE_ENVIRONMENT", "")
port = re.search(r"(?:localhost|127\.0\.0\.1):(\d+)", service_text)
binding = re.search(r"^\s*ServerName\s+(\S+)", text, re.M)
aliases = []
seen = {binding.group(1).lower()} if binding else set()
for line in text.splitlines():
    fields = line.split("#", 1)[0].split()
    if len(fields) > 1 and fields[0].lower() == "serveralias":
        for alias in fields[1:]:
            if alias.lower() not in seen:
                aliases.append(alias)
                seen.add(alias.lower())
exec(os.environ.pop("DATABASE_CODE"))
database = {"database": "Unknown", "database_name": ""}
# The .NET the site runs, from the folder and dll its service starts
working = re.search(r"^WorkingDirectory=(.+)$", service_text, re.M)
started = re.search(r"([^\s/]+)\.dll\b", service_text)
try:
    dotnet = dotnet_runtime(working.group(1).strip().strip('"') if working else Path("/var/www", site), started.group(1) if started else "")
except OSError:
    dotnet = ""
try:
    database = database_details(Path("/var/www", site), environment, variables)
except (OSError, ValueError):
    print("Could not read remote database configuration", file=__import__("sys").stderr)
try:
    note = Path("/var/lib/vns-managed", site)
    managed = os.environ.get("MAIN_SITE", "") + "\n" + os.environ.get("MAIN_HOST", "") + "\n"
    if os.environ.get("MAIN_SITE") and Path("/var/www", site).is_dir() and (not note.is_file() or note.read_text() != managed):
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(managed)
except OSError as exc:
    print("Could not write the management note: %s" % exc, file=__import__("sys").stderr)
# What it uses there, where Harbor runs there too and samples its sites (Server health): its memory, CPU and folder
usage = None
try:
    import importlib.util
    spec = importlib.util.spec_from_file_location("server_health", "/opt/harbor/current/lib/server_health.py")
    if spec and Path(spec.origin).is_file():
        health = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(health)
        usage = {unit.lower(): value for unit, value in health.sites_latest().items()}.get(site.lower())
        # A static one (no service of its own): its folder on disk alone
        if usage is None and hasattr(health, "sites_disk"):
            usage = health.sites_disk().get(site.lower())
except Exception as exc:
    print("Could not read what it uses: %s" % exc, file=__import__("sys").stderr)
# How many files changed in its folder since the start of its history there (Harbor's Changes, 1.0.278): its button's count
changed = None
# And how many have earlier versions: its button is History when nothing changed but some do, as a site's here
kept = 0
try:
    import importlib.util
    spec = importlib.util.spec_from_file_location("site_history", "/opt/harbor/current/lib/site_history.py")
    if spec and Path(spec.origin).is_file():
        history = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(history)
        folder = str(Path("/var/www", site))
        if history.started(folder):
            changed = len(history.changes(folder))
            kept = len(history.kept_files(folder)) if not changed and hasattr(history, "kept_files") else 0
except Exception as exc:
    print("Could not read its changes: %s" % exc, file=__import__("sys").stderr)
# Its own Blocking rules there, counted as a site's here (blocking_summary in admin/app.py): its card's badge
blocking = None
try:
    rules = Path("/var/lib/harbor/gate", site + ".json")
    rules = json.loads(rules.read_text()) if rules.is_file() else {}
    counts = {key: len(rules.get(key) or []) for key in ("countries", "continents", "block", "allow", "exempt")}
    if rules.get("mode") == "only":
        blocking = {"only": len(rules.get("only") or [])}
    elif counts["countries"] or counts["continents"] or counts["block"]:
        blocking = counts
except Exception as exc:
    print("Could not read its Blocking: %s" % exc, file=__import__("sys").stderr)
print(json.dumps({
    "blocking": blocking,
    "changes": changed,
    "kept": kept,
    "usage": usage,
    # A Harbor there with Changes and AI (1.0.278): the admin here opens them on it, through its SSH (ask)
    "harbor": Path("/opt/harbor/current/lib/site_history.py").is_file(),
    "unit": site if service.is_file() else "",
    "state": state.stdout.strip() if service.is_file() else "",
    "exists": Path("/var/www", site).is_dir(),
    "scheme": "https" if secure else "http",
    "https": secure and bool(certificate and Path(certificate.group(1)).is_file()),
    "environment": environment,
    "dotnet": dotnet,
    **database,
    "binding": binding.group(1) if binding else "",
    "aliases": aliases,
    "port": port.group(1) if port else "",
    # Its own custom scripts, in the scripts folder of its site folder, and whether they are root's alone (else not run)
    "custom_scripts": sorted(path.name for path in Path("/var/www", site, "scripts").glob("*.sh") if path.is_file())
        if Path("/var/www", site, "scripts").is_dir() else [],
    "custom_scripts_safe": not Path("/var/www", site, "scripts").is_dir() or all(
        item.lstat().st_uid == 0 and not item.lstat().st_mode & 0o022
        for item in [Path("/var/www", site, "scripts"), *Path("/var/www", site, "scripts").glob("*.sh")]),
}))
PY
'''

# A custom script's name: a file in the scripts folder, never a path or a hidden file
SCRIPT_NAME = re.compile(r"[\w-][\w.-]{0,99}\.sh")

# An environment's own custom script run as root, in its site folder: only when root owns it and its folder and no one
# else may write them, as the admin runs a site's scripts here (a site's app user could otherwise put in its own)
RUN_SCRIPT = '''set -euo pipefail
folder="/var/www/$SITE/scripts"
file="$folder/$SCRIPT"
[[ -f $file ]] || { echo "There is no $SCRIPT in $folder."; exit 1; }
for item in "$folder" "$file"; do
	read -r owner mode < <(stat -c "%u %a" "$item")
	if [[ $owner != 0 ]] || (( 8#$mode & 8#022 )); then
		echo "$SCRIPT is not run: $item can be changed by someone other than root, and it runs as root."
		echo "Check what it does, then an administrator makes the scripts root's with Make them root's… in Run custom script"
		echo "(or: chown -R root:root $folder && chmod -R go-w $folder)"
		exit 1
	fi
done
cd "/var/www/$SITE"
exec bash "$file"
'''

# Read, save, rename or delete an environment's own custom script: JSON in, JSON out. Saved as root, so it may be run.
SCRIPTS = '''import json, os, re, sys
from pathlib import Path
request = json.load(sys.stdin)
folder = Path("/var/www", os.environ["SITE"], "scripts")
path = folder / os.environ["SCRIPT"]
action = request.get("action")
if action == "read":
    print(json.dumps({"content": path.read_text(encoding="utf-8") if path.is_file() else ""}))
elif action == "save":
    # Root's, also in a folder someone else can change: that folder is made root's only by Make them root's
    if not folder.is_dir():
        folder.mkdir(mode=0o755)
        os.chown(folder, 0, 0)
        os.chmod(folder, 0o755)
    path.write_text(str(request.get("content", "")), encoding="utf-8")
    os.chown(path, 0, 0)
    os.chmod(path, 0o755)
    print(json.dumps({"ok": True}))
elif action == "delete":
    if path.is_file():
        path.unlink()
    print(json.dumps({"ok": True}))
elif action == "secure":
    # The folder and all in it root's, and no one else may write them; links are left as they are
    for here, folders, files in os.walk(folder) if folder.is_dir() else []:
        for item in [Path(here), *(Path(here, name) for name in folders + files)]:
            if item.is_symlink():
                continue
            os.chown(item, 0, 0)
            os.chmod(item, item.stat().st_mode & 0o7755)
    print(json.dumps({"ok": True}))
elif action == "rename":
    # A refusal is an answer, shown as the admin's own: not a failure of the connection
    name = str(request.get("name", ""))
    if not re.fullmatch(r"[\\w-][\\w.-]{0,99}\\.sh", name):
        print(json.dumps({"error": "Use letters, numbers, . _ and - for the script's name, ending in .sh"}))
        sys.exit(0)
    if not path.is_file():
        print(json.dumps({"error": "The script is gone."}))
        sys.exit(0)
    if (folder / name).exists():
        print(json.dumps({"error": name + " is there already."}))
        sys.exit(0)
    path.rename(folder / name)
    print(json.dumps({"ok": True}))
else:
    print(json.dumps({"error": "Unknown script action"}))
    sys.exit(1)
'''

SERVICE = r'''set -euo pipefail
systemctl "${ACTION}" "${UNIT}.service"
# Started: asked until it answers, so its slow first request is not a visitor's. Nothing waits for it
if [[ ${ACTION} != stop ]]; then
	systemd-run --quiet --collect /usr/bin/python3 /opt/harbor/current/lib/keep_alive.py --wake "${SITE}" >/dev/null 2>&1 || true
fi
'''

LOGS = r'''set -euo pipefail
if [[ ${ACTION} == logs ]]; then
	journalctl -u "${UNIT}.service" -n 300 --no-pager -o short-iso
else
	rc=0
	TERM=xterm-256color SYSTEMD_COLORS=1 systemctl status "${UNIT}.service" --no-pager -l || rc=$?
	[[ ${rc} -eq 0 || ${rc} -eq 3 ]]
fi
'''

INTERACTIVE = {
    'edit_service': 'set -e; nano "/etc/systemd/system/$UNIT.service"; read -r -p "Reload daemon and restart service? [Y/n]: " answer; if [[ ! $answer =~ ^[nN] ]]; then systemctl daemon-reload; systemctl restart "$UNIT.service"; systemctl status "$UNIT.service" --no-pager; fi',
    'edit_conf': 'set -e; nano "/etc/apache2/sites-available/$SITE.conf"; read -r -p "Test config and reload Apache? [Y/n]: " answer; if [[ ! $answer =~ ^[nN] ]]; then apache2ctl configtest; systemctl reload apache2; fi',
    'shell': 'cd "/var/www/$SITE" && export force_color_prompt=yes && exec bash -il',
}


def remote_environment(system, name, target="prod"):
    site = site_named(system, name)
    environment = settings.load(system, site.site_root, target)
    if environment.LOCAL_PATH or environment.windows:
        raise Stop("This is not a remote production target.")
    try:
        normalize_site_name(environment.FOLDER)
    except ValueError:
        raise Stop("Invalid site name. Use a DNS name containing only letters, numbers, dots and hyphens.") from None
    if not HOST.fullmatch(environment.IP):
        raise Stop("Invalid remote host.")
    if not USER.fullmatch(environment.USER):
        raise Stop("Invalid SSH username.")
    if not environment.SSH_PORT.isdigit() or not 1 <= int(environment.SSH_PORT) <= 65535:
        raise Stop("Invalid SSH port.")
    return site, environment


def ask(system, name, target, method, path, raw=None, client=None):
    """Harbor's admin where the environment is, asked as root there (harbor master call, over the environment's own
    SSH): {status, body, …}, or Stop. The admin here sends only its Changes, Blocking and AI on the environment's own site"""
    from harbor.server import master
    _, environment = remote_environment(system, name, target)
    command, sent = master.call_command(method, path, raw=raw, client=client)
    result = settings.remote_exec(system, environment, command, input=sent, check=False, capture=True)
    return master.answered(environment.IP, result)


def assignments(**values):
    return " ".join(f"{key}={shlex.quote(value)}" for key, value in values.items())


def remote_action(system, name, action, target="prod"):
    site, environment = remote_environment(system, name, target)
    values = {"SITE": environment.FOLDER, "UNIT": service_name(environment.FOLDER)}
    if action == "status":
        here = system.output("hostname", "-f", check=False) or system.output("hostname", check=False)
        # Tells the admin on the server that this site is managed from here, so it cannot be copied there
        variables = assignments(**values, DATABASE_CODE=(LIB / "database_info.py").read_text().rstrip("\n"), MAIN_SITE=site.name, MAIN_HOST=here)
        result = settings.remote_run(system, environment, variables, STATUS, check=False)
    elif action in ("start", "stop", "restart"):
        result = settings.remote_run(system, environment, assignments(**values, ACTION=action), SERVICE, check=False)
    elif action in ("logs", "check_service"):
        result = settings.remote_run(system, environment, assignments(**values, ACTION=action), LOGS, check=False)
    elif action in INTERACTIVE:
        command = f"env TERM=xterm-256color COLORTERM=truecolor {assignments(**values)} bash -c {shlex.quote(INTERACTIVE[action])}"
        result = settings.remote_exec(system, environment, command, tty=True, check=False)
    elif action in ("run_script", "scripts"):
        script = os.environ.get("VNS_SCRIPT", "")
        if not SCRIPT_NAME.fullmatch(script):
            raise Stop("Invalid script name. Use letters, numbers, . _ and -, ending in .sh.")
        variables = assignments(**values, SCRIPT=script)
        if action == "run_script":
            command = f"env TERM=xterm-256color COLORTERM=truecolor {variables} bash -c {shlex.quote(RUN_SCRIPT)}"
            result = settings.remote_exec(system, environment, command, tty=True, check=False)
        else:
            result = settings.remote_exec(system, environment, f"env {variables} python3 -c {shlex.quote(SCRIPTS)}", check=False)
    elif action in ("files", "config", "sqlite"):
        from harbor.core.names import standalone
        code = standalone((LIB / {"config": "managed_config.py", "sqlite": "sqlite_editor.py"}.get(action, "remote_files.py")).read_text()).rstrip("\n")
        result = settings.remote_exec(system, environment, f"env {assignments(**values)} python3 -c {shlex.quote(code)}", check=False)
    else:
        raise Stop(f"Unknown remote action: {action}")
    if not result.ok:
        raise Stop("", result.returncode)
