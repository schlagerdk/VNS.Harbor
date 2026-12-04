"""Read, save and apply allowlisted site configuration files."""
import json
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
# Sent to another server (python3 -c), the names come with it (harbor.core.names.standalone): there is no file beside
if "normalize_site_name" not in globals():
    _spec = importlib.util.spec_from_file_location("vns_domain_names", Path(__file__).with_name("domain_names.py"))
    _domains = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_domains)
    normalize_site_name = _domains.normalize_site_name
    service_name = _domains.service_name

SERVICE_DIR = Path("/etc/systemd/system")
APACHE_DIR = Path("/etc/apache2/sites-available")


def handle(unit, data):
    normalize_site_name(unit)
    kind = data.get("kind")
    if kind not in ("service", "conf"):
        raise ValueError("Unknown configuration type")
    path = SERVICE_DIR / (service_name(unit) + ".service") if kind == "service" else APACHE_DIR / (unit + ".conf")
    if not path.is_file():
        raise ValueError("Configuration file not found: " + str(path))
    action = data.get("action")
    if action == "read":
        encoding = data.get("encoding", "utf-8")
        if encoding not in ("utf-8", "cp1252", "cp850", "iso-8859-1"):
            raise ValueError("Unsupported configuration encoding")
        try:
            content = path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            if encoding != "utf-8":
                raise ValueError(f"Cannot decode this file as {encoding}. Select another encoding.") from exc
            return {"path": str(path), "encoding_required": True,
                    "message": f"This file is not valid UTF-8 (byte {exc.start}). Select its original encoding; no changes have been made."}
        return {"path": str(path), "content": content, "encoding": encoding}
    if action == "save":
        content = data.get("content")
        if not isinstance(content, str) or "\0" in content:
            raise ValueError("Expected text configuration content")
        # Write in place to preserve ownership and permissions.
        path.write_text(content, encoding="utf-8")
        return {"ok": True}
    if action == "apply":
        # Apache's: one change to it at a time on the server, as Harbor's own (harbor/core/apache_lock.py; this runs on
        # another server too, where there may be no harbor to import), and running after the reload
        locked = ["flock", "-w", "900", "/run/lock/harbor-apache.lock"] if kind != "service" and shutil.which("flock") else []
        commands = ([["systemctl", "daemon-reload"], ["systemctl", "restart", service_name(unit) + ".service"]]
                    if kind == "service" else [locked + ["apache2ctl", "configtest"], locked + ["systemctl", "reload", "apache2"]])
        output = []
        ran = kind != "service" and subprocess.run(["systemctl", "is-active", "--quiet", "apache2"], check=False).returncode == 0
        for command in commands:
            result = subprocess.run(command, capture_output=True, text=True, timeout=960, check=True)
            output.append(result.stdout + result.stderr)
        if ran and subprocess.run(["systemctl", "is-active", "--quiet", "apache2"], check=False).returncode:
            output.append("Apache had stopped: it is started again")
            subprocess.run(locked + ["systemctl", "start", "apache2"], capture_output=True, text=True, timeout=960, check=False)
        return {"ok": True, "output": "\n".join(output)}
    raise ValueError("Unknown configuration action")


if __name__ == "__main__":
    try:
        result = handle(os.environ["SITE"], json.load(sys.stdin))
    except subprocess.CalledProcessError as exc:
        print(json.dumps({"error": (exc.stderr or exc.stdout or str(exc)).strip()}))
        sys.exit(1)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
    print(json.dumps(result))
