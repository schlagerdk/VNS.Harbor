#!/bin/bash
# Usage: remote_site.sh <site> <status|start|stop|restart|logs|check_service|edit_service|edit_conf|shell|files|config>
set -euo pipefail
cd "$(dirname "$0")"
source lib/common.sh
source lib/prod.sh
_site=${1:-}
_action=${2:-}
validate_site_name "${_site}"
set_site_vars
load_prod_settings
[[ -z ${PROD_LOCAL_PATH} && ${PROD_TARGET:-} != windows ]] || { echo "This is not a remote production target." >&2; exit 1; }
validate_site_name "${PROD_FOLDER}"
[[ ${PROD_IP} =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]] || { echo "Invalid remote host." >&2; exit 1; }
[[ ${PROD_USER} =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,63}$ ]] || { echo "Invalid SSH username." >&2; exit 1; }
[[ ${PROD_SSH_PORT} =~ ^[0-9]+$ && ${PROD_SSH_PORT} -ge 1 && ${PROD_SSH_PORT} -le 65535 ]] || { echo "Invalid SSH port." >&2; exit 1; }
printf -v _vars 'SITE=%q UNIT=%q' "${PROD_FOLDER}" "$(normalize_dns_name "${PROD_FOLDER}" unit)"
case "${_action}" in
	status)
		_database_code=$(cat lib/database_info.py)
		printf -v _vars '%s DATABASE_CODE=%q' "${_vars}" "${_database_code}"
		# Tells the admin on the server that this site is managed from here, so it cannot be copied there
		printf -v _vars '%s MAIN_SITE=%q MAIN_HOST=%q' "${_vars}" "${_site}" "$(hostname -f 2>/dev/null || hostname)"
		prod_run "${_vars}" <<'REMOTE'
set -euo pipefail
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
REMOTE
		;;
	start|stop|restart)
		prod_run "${_vars} ACTION=${_action}" <<'REMOTE'
set -euo pipefail
systemctl "${ACTION}" "${UNIT}.service"
REMOTE
		;;
	logs|check_service)
		prod_run "${_vars} ACTION=${_action}" <<'REMOTE'
set -euo pipefail
if [[ ${ACTION} == logs ]]; then
	journalctl -u "${UNIT}.service" -n 300 --no-pager -o short-iso
else
	rc=0
	TERM=xterm-256color SYSTEMD_COLORS=1 systemctl status "${UNIT}.service" --no-pager -l || rc=$?
	[[ ${rc} -eq 0 || ${rc} -eq 3 ]]
fi
REMOTE
		;;
	edit_service|edit_conf|shell)
		case "${_action}" in
			edit_service)
				_code='set -e; nano "/etc/systemd/system/$UNIT.service"; read -r -p "Reload daemon and restart service? [Y/n]: " answer; if [[ ! $answer =~ ^[nN] ]]; then systemctl daemon-reload; systemctl restart "$UNIT.service"; systemctl status "$UNIT.service" --no-pager; fi'
				;;
			edit_conf)
				_code='set -e; nano "/etc/apache2/sites-available/$SITE.conf"; read -r -p "Test config and reload Apache? [Y/n]: " answer; if [[ ! $answer =~ ^[nN] ]]; then apache2ctl configtest; systemctl reload apache2; fi'
				;;
			shell) _code='cd "/var/www/$SITE" && export force_color_prompt=yes && exec bash -il' ;;
		esac
		printf -v _command 'env TERM=xterm-256color COLORTERM=truecolor %s bash -c %q' "${_vars}" "${_code}"
		prod_exec "${_command}" tty
		;;
	files|config)
		if [[ ${_action} == config ]]; then
			_code=$(cat lib/managed_config.py)
		else
			_code=$(cat lib/remote_files.py)
		fi
		printf -v _command 'env %s python3 -c %q' "${_vars}" "${_code}"
		prod_exec "${_command}"
		;;
	*)
		echo "Unknown remote action: ${_action}" >&2
		exit 1
		;;
esac
