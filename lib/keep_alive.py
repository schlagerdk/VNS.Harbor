"""Send periodic HTTP requests to active dynamic sites on this server, and to the sites' environments on other servers."""
import argparse
import fcntl
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

_domains_spec = importlib.util.spec_from_file_location(
    "vns_keep_alive_domains", Path(__file__).with_name("domain_names.py"))
_domains = importlib.util.module_from_spec(_domains_spec)
_domains_spec.loader.exec_module(_domains)
service_name = _domains.service_name
_report_spec = importlib.util.spec_from_file_location("vns_site_report", Path(__file__).with_name("site_report.py"))
report = importlib.util.module_from_spec(_report_spec)
_report_spec.loader.exec_module(report)
_working_spec = importlib.util.spec_from_file_location("vns_working", Path(__file__).with_name("working.py"))
working = importlib.util.module_from_spec(_working_spec)
_working_spec.loader.exec_module(working)


CONFIG = Path("/etc/vns/keep-alive.json")
STATE = Path("/var/lib/vns/keep-alive")
DEFAULTS = {"enabled": True, "interval_minutes": 5}


def validate(data):
    """enabled and interval_minutes, and the report of what is wrong with the sites (site_report), when it has one"""
    if not isinstance(data, dict) or not set(DEFAULTS) <= set(data) <= set(DEFAULTS) | {"report"}:
        raise ValueError("Expected enabled and interval_minutes settings")
    if "report" in data:
        data = {**data, "report": report.validate_report(data["report"])}
    if not isinstance(data["enabled"], bool):
        raise ValueError("Enabled must be a boolean")
    interval = data["interval_minutes"]
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 1440:
        raise ValueError("Interval must be a whole number from 1 to 1440 minutes")
    return data


def load(path=CONFIG):
    return validate(json.loads(path.read_text(encoding="utf-8")))


def save(data, path=CONFIG):
    validate(data)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".keep-alive-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def site_url(name, configs=Path("/etc/apache2/sites-available")):
    """The address a site here answers at, from its Apache configuration (its ServerName), or None"""
    try:
        config = (configs / (name + ".conf")).read_text(encoding="utf-8")
    except OSError:
        return None
    binding = re.search(r"(?m)^\s*ServerName\s+([A-Za-z0-9.-]{1,253})\s*$", config)
    return f"{'https' if ':443>' in config else 'http'}://{binding[1]}/" if binding else None


def dynamic_command(service):
    """The command a site's service runs, when it is a site of its own here (.NET or Python): None for one that is not"""
    if not service.is_file():
        return None
    command = re.search(r"(?m)^ExecStart=(.+)$", service.read_text(encoding="utf-8"))
    return command[1] if command and re.search(r"(?:/dotnet\s|/gunicorn\s|/python3?\s)", command[1]) else None


def local_request(name, command, configs):
    """The request that reaches a site's own app on its loopback port, as Apache sends it on: (request, config)"""
    ports = set(re.findall(r"(?:localhost|127\.0\.0\.1):(\d+)", command))
    if len(ports) != 1 or not 1 <= int(next(iter(ports))) <= 65535:
        raise ValueError("Active webservice has no unambiguous loopback HTTP port")
    config = (configs / (name + ".conf")).read_text(encoding="utf-8")
    binding = re.search(r"(?m)^\s*ServerName\s+(\S+)", config)
    if not binding:
        raise ValueError("Apache configuration has no binding")
    request = urllib.request.Request(
        "http://127.0.0.1:" + next(iter(ports)) + "/",
        headers={"Host": binding[1], "X-Forwarded-Proto": "https" if ":443>" in config else "http",
                 "User-Agent": "VNS-KeepAlive", "Cache-Control": "no-cache"})
    return request, config


EXPIRY_STOPPED = Path("/var/lib/harbor/expiry-stopped")


def starting(unit, clock=time.monotonic):
    """Whether a service was started a moment ago (a restart, the server's own start), and not again by itself as one that
    keeps failing is: that one is a problem"""
    try:
        shown = subprocess.run(["systemctl", "show", unit, "-p", "ActiveEnterTimestampMonotonic", "-p", "NRestarts"],
                               capture_output=True, text=True, timeout=10).stdout
        values = dict(line.split("=", 1) for line in shown.splitlines() if "=" in line)
        return int(values["NRestarts"]) == 0 and 0 <= clock() - int(values["ActiveEnterTimestampMonotonic"]) / 1e6 < working.GRACE
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return False


def warm_sites(web_root=Path("/var/www"), services=Path("/etc/systemd/system"),
               configs=Path("/etc/apache2/sites-available"), results=None, certificates=None):
    """Request each active site here. With results, what is wrong with each is added to it: {name, problems}. One that
    does not answer while it is published, restarted and the like (working.py) has no problem but busy: True."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    certificates = certificates or report.certificate_problems
    failures = []
    for folder in sorted(web_root.iterdir()):
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            unit = service_name(folder.name) + ".service"
            command = dynamic_command(services / unit)
            if not command:
                continue
            state = subprocess.run(["systemctl", "is-active", unit], capture_output=True,
                                   text=True, timeout=10)
            if state.returncode in (3, 4):
                # Failed by itself, or stopped while Apache still serves it (visitors see the page that says it is
                # updating): each a problem of its own, so the report can leave out a site stopped on purpose
                if results is not None:
                    if (EXPIRY_STOPPED / service_name(folder.name)).is_file():
                        # Stopped with its last day (Expiry): as it is to be
                        results.append({"name": folder.name, "url": site_url(folder.name, configs), "problems": {}})
                    elif working.busy(service_name(folder.name)):
                        results.append({"name": folder.name, "url": site_url(folder.name, configs), "problems": {}, "busy": True})
                    elif state.stdout.strip() == "failed":
                        results.append({"name": folder.name, "url": site_url(folder.name, configs), "problems": {"service": f"{unit} has failed"}})
                    elif (Path("/etc/apache2/sites-enabled") / (folder.name + ".conf")).exists():
                        results.append({"name": folder.name, "url": site_url(folder.name, configs),
                                        "problems": {"stopped": "Visitors see the page that says it is updating"}})
                continue
            if state.returncode != 0:
                raise RuntimeError("Could not read service state")
            request, config = local_request(folder.name, command, configs)
            binding = re.search(r"(?m)^\s*ServerName\s+(\S+)", config)
            problems = {}
            try:
                with opener.open(request, timeout=15) as response:
                    response.read(1)
            except urllib.error.HTTPError as exc:
                # A redirect or login challenge still proves the application received the request.
                if exc.code not in (301, 302, 303, 307, 308, 401, 403):
                    problems["down"] = f"HTTP {exc.code}"
                exc.close()
            except (OSError, urllib.error.URLError) as exc:
                problems["down"] = str(getattr(exc, "reason", exc))
            # Asked once it did not answer: the work can have begun meanwhile
            busy = "down" in problems and (working.busy(service_name(folder.name)) or starting(unit))
            if busy:
                print(f"{folder.name} does not answer, as it is being worked on or has just started: {problems.pop('down')}")
            # Its certificate as Apache here serves it, by its name
            if ":443>" in config and results is not None:
                problems.update(certificates(binding[1], "127.0.0.1"))
            if results is not None:
                results.append({"name": folder.name, "url": site_url(folder.name, configs), "problems": problems, **({"busy": True} if busy else {})})
            if "down" in problems:
                raise RuntimeError(problems["down"])
        except (OSError, ValueError, RuntimeError, urllib.error.URLError, subprocess.SubprocessError) as exc:
            print(f"Keep-alive failed for {folder.name}: {exc}", file=sys.stderr)
            failures.append(folder.name)
    return not failures


def environment_urls(web_root=Path("/var/www")):
    """The public address of every environment on another server, from the sites' saved settings."""
    urls = []
    for site in sorted(web_root.iterdir()) if web_root.is_dir() else []:
        if not site.is_dir() or site.is_symlink():
            continue
        for script in [site / "scripts/publish_prod.sh", *sorted(site.glob("scripts/targets/*/publish_prod.sh"))]:
            try:
                text = script.read_text(encoding="utf-8")
            except OSError:
                continue
            settings = {key: value.strip("'\"") for key, value in re.findall(r"(?m)^(PROD_[A-Z_]+)=(\S*)", text)}
            binding = settings.get("PROD_BINDING", "")
            if settings.get("PROD_LOCAL_PATH") or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", binding):
                continue
            scheme = "http" if settings.get("PROD_HTTPS") == "n" else "https"
            # The environment's id: the older single environment in scripts/ is prod
            target = "prod" if script.parent.name == "scripts" else script.parent.name
            urls.append((f"{site.name}/{target}", f"{scheme}://{binding}/"))
        # A migrated site (phase 6) has its environments' settings in Harbor's copy only
        copy = Path("/var/lib/harbor/sites") / site.name
        if (copy / "migrated.json").is_file():
            for path in sorted((copy / "environments").glob("*.json")):
                try:
                    found = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                binding = str(found.get("BINDING", ""))
                if found.get("LOCAL_PATH") or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", binding):
                    continue
                urls.append((f"{site.name}/{path.stem}", f"{'http' if found.get('HTTPS') == 'n' else 'https'}://{binding}/"))
    return urls


SERVERS = Path("/var/lib/harbor/servers.json")


def windows_urls(web_root=Path("/var/www"), servers=SERVERS):
    """The sites of the Windows servers listed on Web Server, by the binding noted for each (the admin's
    windows-sites.json): [(windows/<server>/<folder>, url)]. One without a binding, or a folder left out, is not asked"""
    try:
        known = json.loads(servers.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    listed = {name: entry for name, entry in (known.items() if isinstance(known, dict) else [])
              if isinstance(entry, dict) and entry.get("kind") == "windows" and entry.get("list_sites")}
    if not listed:
        return []
    # The admin's own data, where it keeps what is noted of each site (its folder in /var/www: its app holds it)
    notes = {}
    for path in sorted(web_root.glob("*/app/windows-sites.json")) if web_root.is_dir() else []:
        try:
            notes = json.loads(path.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            continue
    urls = []
    for name, entry in sorted(listed.items()):
        excluded = {str(folder).lower() for folder in entry.get("exclude") or []}
        for folder, note in sorted((notes.get(name) or {}).items() if isinstance(notes.get(name), dict) else []):
            binding = str((note or {}).get("binding") or "").strip() if isinstance(note, dict) else ""
            if not binding or folder.lower() in excluded:
                continue
            # A binding as noted: a name, or an address with its scheme
            url = binding if re.match(r"https?://", binding) else f"https://{binding}"
            host = url.split("://", 1)[1].split("/", 1)[0]
            if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}(?::\d{1,5})?", host):
                continue
            urls.append((f"windows/{name}/{folder}", url.rstrip("/") + "/"))
    return urls


REFRESH = re.compile(rb"""<meta[^>]+http-equiv=["']?refresh["']?[^>]*content=["']?\s*(\d+)\s*[;,]\s*url\s*=\s*['"]?([^"'>\s]+)""", re.I)


# In Harbor's page for a site past its last day (lib/site_expired.htm), and in no other
EXPIRED = "Shows that it has expired"
EXPIRED_PAGE = 'data-da="Abonnementet på hjemmesiden er udløbet eller opsagt."'.encode()


def expired_page(response):
    """Whether an error is answered with Harbor's own page for an expired site. Its last day can be known by another
    Harbor server alone (a Windows server's listed site whose address is served by a member now), so the page tells it"""
    try:
        return EXPIRED_PAGE in response.read(16384)
    except (OSError, ValueError, KeyError, AttributeError, http.client.HTTPException):
        return False


def answer(opener, url, hops=5):
    """How an address answers where a visitor lands: a redirect (an HTTP one, or a page that only sends on at once with
    a meta refresh) is followed, a few times, and the page at its end judged. "" when it answers, else why not
    (EXPIRED: with Harbor's page for an expired site)"""
    start = url
    for _ in range(hops + 1):
        request = urllib.request.Request(url, headers={"User-Agent": "VNS-KeepAlive", "Cache-Control": "no-cache"})
        target = None
        try:
            with opener.open(request, timeout=30) as response:
                body = response.read(4096)
            found = REFRESH.search(body) if isinstance(body, bytes) else None
            if found and int(found[1]) <= 5:
                target = found[2].decode("ascii", "replace")
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location") if exc.code in (301, 302, 303, 307, 308) and exc.headers else None
            meant = exc.code in (410, 503) and expired_page(exc)
            exc.close()
            if location:
                target = location
            elif meant:
                return EXPIRED
            elif exc.code in (301, 302, 303, 307, 308, 401, 403):
                # A redirect without where to, or a login: the application received the request
                return ""
            else:
                return f"HTTP {exc.code}" + (f" at {url}" if url != start else "")
        except (OSError, urllib.error.URLError, ValueError) as exc:
            reason = str(getattr(exc, "reason", exc))
            return reason + (f" at {url}" if url != start else "")
        if not target:
            return ""
        url = urllib.parse.urljoin(url, target)
        if not url.startswith(("http://", "https://")):
            return ""
    # Still sending on (a site that sets a cookie and asks again, which a browser keeps): it answered
    return ""


def expired(name, error="HTTP 410", sites=Path("/var/lib/harbor/sites")):
    """Whether an environment (site/target) shows that it or its site has expired (harbor/sites/expiry.py): its 410 is meant,
    and its 503 where it is only stopped"""
    site, _, target = name.partition("/")
    for file in ("expiry.json", f"expiry.{target}.json"):
        try:
            entry = json.loads((sites / site / file).read_text(encoding="utf-8"))
            if entry.get("shown") is True and error.startswith("HTTP 503" if entry.get("then") == "stop" else "HTTP 410"):
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def warm_environments(web_root=Path("/var/www"), opener=None, results=None, found=None, certificates=None):
    """Request the public address of environments on other servers, Linux and Windows alike.
    How each one answered is saved in results, as site/id: {state, checked, error}, so the admin can show
    whether an environment without SSH, on IIS, is running."""
    opener = opener or urllib.request.build_opener(NoRedirect())
    certificates = certificates or report.certificate_problems
    failures = []
    answers = {}
    before = environment_states(results.parent) if results is not None else {}
    # The environments on other servers, and the sites the Windows servers in Servers list on Web Server
    for name, url in [*environment_urls(web_root), *windows_urls(web_root)]:
        # Where a visitor lands: a site whose address only sends on (elements.example.com to an IIS name) is down when
        # the page it sends to is
        error = answer(opener, url)
        # Past its last day: as it is to be, so no problem to report, but not up either (the admin counts it as down)
        rests = error == EXPIRED or (error.startswith(("HTTP 410", "HTTP 503")) and expired(name, error))
        if rests:
            error = ""
        # Published, restarted and the like from here: what it answered before stands until that is done
        busy = bool(error) and working.busy(name)
        if busy:
            print(f"{name} ({url}) does not answer, as it is being worked on: {error}")
            error = ""
        if error:
            print(f"Keep-alive failed for {name} ({url}): {error}", file=sys.stderr)
            failures.append(name)
        if not busy:
            answers[name] = {"state": "failed" if error else "active", "checked": int(time.time()), "error": error, **({"expired": True} if rests else {})}
        elif name in before:
            answers[name] = before[name]
        if found is not None:
            problems = {"down": error} if error else {}
            if url.startswith("https://"):
                problems.update(certificates(url.split("/")[2]))
            found.append({"name": name, "url": url, "problems": problems, **({"busy": True} if busy else {})})
    if results is not None:
        try:
            results.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(dir=results.parent, prefix=".environments-")
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(answers, stream, indent=2)
            os.chmod(temporary, 0o644)
            os.replace(temporary, results)
        except OSError as exc:
            print(f"Keep-alive could not save the environment states: {exc}", file=sys.stderr)
    return not failures


def environment_states(state=STATE, max_age=1800):
    """What keep-alive last saw of each environment on another server, while it is recent"""
    try:
        data = json.loads((state / "environments.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {name: value for name, value in data.items() if isinstance(value, dict)
            and isinstance(value.get("checked"), int) and 0 <= now - value["checked"] <= max_age}


# After the server starts: every site woken at once, each asked again until it answers (its app may still be starting),
# a few side by side; given up on after WAKE_FOR. Nothing is reported: the keep-alive job does that, as always
WAKE_FOR = 10 * 60
WAKE_SIDE_BY_SIDE = 6
# Seconds between two tries: short, as its first request only starts the slow part once the app listens
WAKE_EVERY = 1


def wake_one(name, request, opener, deadline, clock=time.monotonic, pause=time.sleep):
    """One site asked until its app answers (a redirect or a login is an answer; a 5xx is not yet): seconds it took, or
    None when it did not by the deadline"""
    began = clock()
    while True:
        try:
            with opener.open(request, timeout=60) as response:
                response.read(1)
            return clock() - began
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code < 500:
                return clock() - began
        except (OSError, urllib.error.URLError):
            pass
        if clock() + WAKE_EVERY > deadline:
            return None
        pause(WAKE_EVERY)


def wake(web_root=Path("/var/www"), services=Path("/etc/systemd/system"), configs=Path("/etc/apache2/sites-available"),
         config=CONFIG, opener=None, clock=time.monotonic, pause=time.sleep, only=""):
    """Every .NET and Python site and environment here woken right after the server starts (harbor-wake.service), not when the
    keep-alive job comes round: their first request is the slow one (Umbraco builds its caches and views). With only, that
    one site or environment, after its publish. Not when keep-alive is turned off. Whether every one answered"""
    from concurrent.futures import ThreadPoolExecutor
    try:
        if not load(config)["enabled"]:
            print("Keep-alive is turned off: the sites are not woken.")
            return True
    except (OSError, ValueError):
        pass
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    wanted = service_name(only) if only else ""
    sites = []
    seen = set()
    for folder in sorted(web_root.iterdir()) if web_root.is_dir() else []:
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            unit = service_name(folder.name)
            if wanted and unit != wanted:
                continue
            command = dynamic_command(services / (unit + ".service"))
            if command:
                seen.add(unit)
                sites.append((folder.name, local_request(folder.name, command, configs)[0]))
        except (OSError, ValueError) as exc:
            print(f"{folder.name}: not woken: {exc}", file=sys.stderr)
    # The environments here too, in a folder of their site's (mhs.dk/_production): each a sandboxed service of its own,
    # with an Apache configuration by the service's name
    for service in sorted(services.glob("*.service")) if services.is_dir() else []:
        unit = service.name[:-len(".service")]
        try:
            if unit in seen or wanted and unit != wanted or not re.search(r"(?m)^RootDirectory=/var/lib/vns-roots/", service.read_text(encoding="utf-8")):
                continue
            command = dynamic_command(service)
            if command and (configs / (unit + ".conf")).is_file():
                sites.append((unit, local_request(unit, command, configs)[0]))
        except (OSError, ValueError) as exc:
            print(f"{unit}: not woken: {exc}", file=sys.stderr)
    deadline = clock() + WAKE_FOR
    with ThreadPoolExecutor(max_workers=max(1, min(WAKE_SIDE_BY_SIDE, len(sites)))) as pool:
        took = list(pool.map(lambda site: wake_one(site[0], site[1], opener, deadline, clock, pause), sites))
    for (name, _), seconds in zip(sites, took):
        print(f"{name}: {'awake after %ds' % seconds if seconds is not None else 'did not answer within %d minutes' % (WAKE_FOR // 60)}")
    return all(seconds is not None for seconds in took)


WAKE_UNIT = Path("/etc/systemd/system/harbor-wake.service")


def install_wake(script, unit=WAKE_UNIT, run=subprocess.run):
    """The service that wakes the sites each time the server starts. Started without holding up the boot (exec, not
    oneshot): the sites' own services start as they always do, and are asked until they answer"""
    text = ("[Unit]\nDescription=Harbor: wake every site as soon as the server has started\n"
            "Wants=network-online.target\nAfter=network-online.target apache2.service\n\n"
            f"[Service]\nType=exec\nExecStart=/usr/bin/python3 {script} --wake\nTimeoutStartSec=15min\n\n"
            "[Install]\nWantedBy=multi-user.target\n")
    if not unit.is_file() or unit.read_text(encoding="utf-8") != text:
        unit.write_text(text, encoding="utf-8")
        unit.chmod(0o644)
        run(["systemctl", "daemon-reload"], check=False)
    run(["systemctl", "enable", unit.name], check=False, capture_output=True)


def run(config=CONFIG, state=STATE):
    settings = load(config)
    if not settings["enabled"]:
        return True
    state.mkdir(parents=True, exist_ok=True)
    with (state / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        previous = state / "last-run"
        now = time.time()
        last = float(previous.read_text()) if previous.exists() else 0
        if 0 <= now - last < settings["interval_minutes"] * 60:
            return True
        previous.write_text(str(now), encoding="utf-8")
        found = []
        local = warm_sites(results=found)
        remote = warm_environments(results=state / "environments.json", found=found)
        # What is wrong goes into the log, and to the report's recipients as it says
        try:
            report.record(found, settings.get("report"), state, now=now)
        except OSError as exc:
            print(f"Keep-alive could not keep its log: {exc}", file=sys.stderr)
        return local and remote


def install(config=CONFIG, cron=Path("/etc/cron.d/vns-keep-alive")):
    script = Path(__file__).resolve()
    # From a Harbor release it is named through /opt/harbor/current, so the job runs the release in use
    release = re.fullmatch(r"/opt/harbor/releases/[^/]+/(.+)", str(script))
    if release:
        script = Path("/opt/harbor/current") / release[1]
    if re.search(r"\s|%", str(script)):
        raise ValueError("Cron installation requires a repository path without spaces or percent signs")
    config.parent.mkdir(parents=True, exist_ok=True)
    if not config.exists():
        save(DEFAULTS, config)
    else:
        load(config)
    cron.write_text(
        "SHELL=/bin/bash\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
        f'* * * * * root /usr/bin/python3 "{script}" 2>&1 | /usr/bin/logger -t vns-keep-alive\n',
        encoding="utf-8")
    cron.chmod(0o644)
    if cron == Path("/etc/cron.d/vns-keep-alive"):
        install_wake(script)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--wake", nargs="?", const="", metavar="SITE",
                        help="wake every site now, each asked until it answers (run after the server starts), or one site (after its publish)")
    parser.add_argument("--test-report", action="store_true", help="check every site now, mail a test report, and print it as JSON")
    args = parser.parse_args()
    try:
        if args.install:
            install()
            return 0
        if args.wake is not None:
            return 0 if wake(only=args.wake) else 1
        if args.test_report:
            found = []
            warm_sites(results=found)
            warm_environments(found=found)
            settings = load()
            # A report as typed in the admin, not saved yet, comes on stdin
            given = sys.stdin.read() if not sys.stdin.isatty() else ""
            chosen = report.validate_report({**json.loads(given), "enabled": False}) if given.strip() else settings.get("report")
            print(json.dumps(report.test_report(found, chosen, socket.gethostname())))
            return 0
        clean_exports()
        return 0 if run() else 1
    except (OSError, ValueError) as exc:
        print(f"Keep-alive failed: {exc}", file=sys.stderr)
        return 1


def clean_exports():
    """Exports downloaded more than 72 hours ago are deleted (Settings, Export): only where there are any"""
    harbor = Path("/opt/harbor/current/bin/harbor")
    if not Path("/var/lib/harbor/exports").is_dir() or not harbor.is_file():
        return
    try:
        subprocess.run(["/usr/bin/python3", str(harbor), "site", "export-cleanup"], capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Exports were not cleaned up: {exc}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
