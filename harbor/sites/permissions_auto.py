"""Fix permissions by itself: each night every site on this server is checked as its Fix permissions button checks it
(lib/site_permissions.py), and those with something to fix are fixed. One of Harbor's own jobs, on every server: put in
place by harbor server init and by every update, never one a user changes (it is not in root's crontab, so not in
Scheduled jobs). The button on each site stays, for what comes up between two nights.

  /etc/cron.d/vns-fix-permissions        the job
  /var/lib/harbor/fix-permissions.json   how its last run ended: the sites fixed, and those it could not
"""
import json
import os
from pathlib import Path
import socket
import time

from harbor.core.paths import BIN, LIB

CRON = Path("/etc/cron.d/vns-fix-permissions")
STATE = Path("/var/lib/harbor/fix-permissions.json")
LOG = Path("/var/log/harbor-fix-permissions.log")
HELPER = LIB / "site_permissions.py"
HOUR = 3


def own_minute():
    """A minute of the server's own, so its sites are not all walked at the same moment as another server's"""
    return sum(socket.gethostname().encode()) % 60


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def status(system):
    """{on, at, last}: whether it is on, when it runs, and how its last run ended"""
    return {"on": system.path(CRON).is_file(), "at": f"{HOUR:02d}:{own_minute():02d}", "last": read_json(system.path(STATE), None)}


def cron_text():
    return ("SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
            f"{own_minute()} {HOUR} * * * root /usr/bin/python3 {BIN} server fix-permissions run >> {LOG} 2>&1\n")


def install(system):
    """The job in place, at this server's own minute; run again by every update, so it runs the release in use"""
    cron = system.path(CRON)
    cron.parent.mkdir(parents=True, exist_ok=True)
    cron.write_text(cron_text(), encoding="utf-8")
    os.chmod(cron, 0o644)
    system.say(f"Each night at {status(system)['at']} (server time) every site here is checked as Fix permissions checks it, and fixed where it needs it.")


def helper(system, site, check):
    root = f"/var/www/{site}"
    return system.run("env", *(["CHECK=1"] if check else []), f"SITE={site}", f"ROOT={root}", "python3", str(HELPER), check=False, capture=True)


def run(system, now=None):
    """Its nightly run: each site checked, and fixed where the check finds something. One that cannot be told (no
    service, the admin site's own) is left as it is."""
    from harbor.server.users import site_folders
    fixed, failed = [], []
    for folder in site_folders(system):
        site = folder.name
        # A site locked in the admin (1.0.189): Harbor changes nothing of it, its permissions neither
        if system.path(f"/var/lib/harbor/sites/{site}/locked.json").exists():
            system.say(f"{site}: locked, left as it is")
            continue
        result = helper(system, site, True)
        try:
            found = json.loads((result.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            found = {"needed": None, "error": (result.stderr or result.stdout or "no answer").strip()[-300:]}
        if not found.get("needed"):
            continue
        outcome = helper(system, site, False)
        if outcome.ok:
            fixed.append({"site": site, "example": found.get("example", "")})
            system.say(f"{site}: fixed ({found.get('example', '')})")
        else:
            failed.append({"site": site, "error": ((outcome.stderr or outcome.stdout or "").strip().splitlines() or ["It stopped."])[-1][:300]})
            system.say(f"{site}: could not be fixed")
    state = system.path(STATE)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"at": int(now or time.time()), "fixed": fixed, "failed": failed}), encoding="utf-8")
    if not fixed and not failed:
        system.say("Every site's permissions are as they should be.")
    return 1 if failed else 0
