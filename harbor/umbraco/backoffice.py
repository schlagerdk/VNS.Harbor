"""A site's connection to Harbor through the VNS.Harbor package (Umbraco 18 and newer), and the backoffice login from the admin.
Phase 9a of dev/HARBOR.md.

  /etc/harbor/secrets/sites/<site>/connection/<environment>.json   the site's token for Harbor's API and its login key
  /var/lib/harbor/sites/<site>/backoffice.json                     the Umbraco user the Backend button logs in as, per environment
  /var/lib/harbor/sites/<site>/backoffice-logins.log              who logged in from the admin, when, as whom
  vns-harbor.json in the folder the site runs from                 what the package reads (root:www-data 0640)

The environment "main" is the site itself. A login link is a one-time token: base64url(JSON) "." base64url(HMAC-SHA256 of
the first part with the login key), the JSON naming the site, the environment, the user, the expiry and a nonce.
"""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import secrets
import shlex
import time
import urllib.parse

from harbor.core.system import Stop
from harbor.environments import settings
from harbor.sites.actions import site_named
from harbor.sites.tools import working_folder
from harbor.state.store import SECRETS, STATE, read_json, write_json
from harbor.umbraco.ai import KEY

LIFETIME = 60
PACKAGE = re.compile(r'<PackageReference\s+Include="VNS\.Harbor"', re.I)
# uSync itself (uSync, or its parts uSync.BackOffice, uSync.Core) in the project
USYNC = re.compile(r'<PackageReference\s+Include="uSync(\.BackOffice|\.Core)?"', re.I)


def uses_package(system, site):
    """The project references VNS.Harbor; or, for a site with no project here (an environment copied from another
    server), its build has the package's dll"""
    root = system.path(site.site_root)
    projects = list(root.glob("*.csproj"))
    if projects:
        return any(PACKAGE.search(path.read_text(errors="replace")) for path in projects)
    return any((folder / "VNS.Harbor.dll").is_file() for folder in (root, root / "_publish"))


def uses_usync(system, site):
    """The project references uSync; or, for a site with no project here, its build has uSync's dll. A uSync folder
    alone is no sign: one is left behind when uSync was taken out"""
    root = system.path(site.site_root)
    projects = list(root.glob("*.csproj"))
    if projects:
        return any(USYNC.search(path.read_text(errors="replace")) for path in projects)
    return any((folder / dll).is_file() for folder in (root, root / "_publish") for dll in ("uSync.BackOffice.dll", "uSync.Core.dll"))


def connection(system, site, environment="main"):
    """The site's token and login key for an environment, made the first time"""
    path = system.path(f"{SECRETS}/{site.name}/connection/{environment}.json")
    found = read_json(path)
    if isinstance(found, dict) and found.get("token") and found.get("login_key"):
        return found
    found = {"token": secrets.token_hex(32), "login_key": secrets.token_hex(32)}
    write_json(path, found, private=True)
    for folder in (system.path("/etc/harbor/secrets"), system.path(SECRETS), path.parent.parent, path.parent):
        folder.chmod(0o700)
    return found


def running_folder(system, site, environment):
    """Where the site of an environment runs: the site's own service folder, or the environment's folder (here, on
    another server, or the IIS site's share on Windows)"""
    if environment == "main":
        return working_folder(system, site)
    return settings.load(system, site.site_root, environment).root


def where(system, site, environment):
    """The environment's settings when it is on another server (Linux or Windows), else None"""
    if environment == "main":
        return None
    found = settings.load(system, site.site_root, environment)
    return None if found.local else found


def read_remote(system, site, environment, name):
    """A file where an environment runs, or "" when it is not there"""
    found = where(system, site, environment)
    folder = running_folder(system, site, environment)
    if found is None:
        path = system.path(f"{folder}/{name}")
        return path.read_text(errors="replace") if path.is_file() else ""
    if found.windows:
        from harbor.environments.windows import Share
        share = Share(system, found).connect()
        result = share.rclone("cat", f"{share.target}/{name}", check=False, capture=True)
        return result.stdout if result.ok else ""
    result = settings.remote_exec(system, found, f"cat {shlex.quote(f'{folder}/{name}')} 2>/dev/null", check=False, capture=True)
    return result.stdout if result.ok else ""


def runs_package(system, site, environment):
    """Whether the environment runs the VNS.Harbor package (it was published with it)"""
    found = where(system, site, environment)
    folder = running_folder(system, site, environment)
    if found is None:
        return system.path(f"{folder}/VNS.Harbor.dll").is_file()
    if found.windows:
        from harbor.environments.windows import Share
        share = Share(system, found).connect()
        listing = share.rclone("lsf", share.target, "--max-depth", "1", "--files-only", check=False, capture=True)
        return any(line.lower() == "vns.harbor.dll" for line in listing.stdout.splitlines())
    return settings.remote_exec(system, found, f"test -f {shlex.quote(f'{folder}/VNS.Harbor.dll')}", check=False, capture=True).ok


def admin_url(system):
    """Harbor's own address: the admin site on this server (the service that runs /var/www/<admin>/app), as its Apache
    config names it. Empty when there is none."""
    from harbor.install.admin import admin_sites
    found = admin_sites(system)
    if found:
        return address(system, site_named(system, found[0]), "main")
    # Its service: its code in its folder (VNS 1.x), or its data there and its code in the release (Harbor)
    services = system.path("/etc/systemd/system")
    for service in sorted(services.glob("*.service")) if services.is_dir() else []:
        try:
            match = re.search(r"(?m)^(?:WorkingDirectory|Environment=HARBOR_ADMIN_DATA)=/var/www/([^/\n]+)/app$", service.read_text(errors="replace"))
        except OSError:
            continue
        if match:
            return address(system, site_named(system, match[1]), "main")
    return ""


def reachable(url):
    """An address of Harbor's a site can ask it at, or "": never this server's own inside (127.0.0.1), which the admin is
    asked at by a Harbor Master, and which is another Harbor, or none, where an environment on another server runs"""
    host = urllib.parse.urlsplit(url if isinstance(url, str) else "").hostname or ""
    return "" if not host or host in ("localhost", "::1", "0.0.0.0") or host.startswith("127.") else url


def connect(system, name, environment="main", harbor_url="", folder=""):
    """vns-harbor.json where the site runs, so the package knows its Harbor, its token and its login key. folder: where a
    new site will run, whose service is not there to say it yet"""
    site = site_named(system, name)
    keys = connection(system, site, environment)
    folder = folder or running_folder(system, site, environment)
    found = where(system, site, environment)
    try:
        before = json.loads(read_remote(system, site, environment, "vns-harbor.json") or "{}")
    except ValueError:
        before = {}
    data = {"harbor": reachable(harbor_url) or reachable((before if isinstance(before, dict) else {}).get("harbor", "")) or admin_url(system), "site": site.name,
            "environment": environment, "token": keys["token"], "loginKey": keys["login_key"]}
    text = json.dumps(data, indent=2) + "\n"
    if found is None:
        path = system.path(f"{folder}/vns-harbor.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o640)
        system.run("chown", "root:www-data", str(path), check=False, capture=True)
        # Never a user's: the site's folder gives their Linux group its files (harbor/server/users.py), not this one
        if system.which("setfacl"):
            system.run("setfacl", "-b", str(path), check=False, capture=True)
    elif found.windows:
        # On the IIS site's share; the site reads it as the app pool's user, as its appsettings.json
        from harbor.environments.windows import Share
        import tempfile
        share = Share(system, found).connect()
        with tempfile.NamedTemporaryFile("w", suffix=".json") as local:
            local.write(text)
            local.flush()
            share.rclone("copyto", local.name, f"{share.target}/vns-harbor.json")
    else:
        # Over SSH, written whole and only readable by root and the site (www-data); the token never in argv
        target = shlex.quote(f"{folder}/vns-harbor.json")
        command = f"umask 027; cat > {target}.new && chown root:www-data {target}.new && mv {target}.new {target}"
        settings.remote_exec(system, found, f"sh -c {shlex.quote(command)}", input=text)
    system.say(f"{site.name} ({environment}) is connected to Harbor.")


def reconnect(system, name, environments=("main",), restart=False):
    """A copied site's connection made its own: its name, its token, and this server's Harbor. Its vns-harbor.json came
    with its files and named the original and the Harbor that managed it, whose environments its dashboard showed. The
    package reads it as the site starts: restart restarts one that runs already"""
    from harbor.core.names import service_name
    site = site_named(system, name)
    if not uses_package(system, site):
        return
    harbor_url = admin_url(system)
    for environment in environments:
        try:
            connect(system, site.name, environment, harbor_url)
        except (Stop, OSError) as error:
            system.warn(f"The connection of {site.name} ({environment}) to Harbor was not written: {error}")
            continue
        if restart:
            unit = site.name if environment == "main" else settings.load(system, site.site_root, environment).FOLDER
            system.run("systemctl", "try-restart", f"{service_name(unit)}.service", check=False)


def backoffice_user(system, name, environment="main"):
    """The Umbraco user for an environment's Backend button: its own, else the site's (an environment's database
    usually has the same users). The package checks that the user is there."""
    users = read_json(system.path(f"{STATE}/{site_named(system, name).name}/backoffice.json")) or {}
    if not isinstance(users, dict):
        return ""
    return users.get(environment) or users.get("main", "")


def set_backoffice_user(system, name, user, environment="main"):
    """The Umbraco user the Backend button logs in as (an email or a login name); empty turns it off"""
    site = site_named(system, name)
    if user and not re.fullmatch(r"[^\s/\\]{1,254}", user):
        raise Stop("Enter the Umbraco user's email or login name.")
    path = system.path(f"{STATE}/{site.name}/backoffice.json")
    users = read_json(path) or {}
    users = users if isinstance(users, dict) else {}
    if user:
        users[environment] = user
    else:
        users.pop(environment, None)
    write_json(path, users)
    system.say(f"The Backend button of {site.name} ({environment}) logs in as {user}." if user else f"The Backend button of {site.name} ({environment}) opens the login.")


def address(system, site, environment):
    """The site's own address: its binding, with https when its Apache config has a certificate"""
    if environment == "main":
        config = system.path(site.config_path)
        text = config.read_text(errors="replace") if config.is_file() else ""
        binding = next((line.split()[1] for line in text.splitlines() if line.split()[:1] == ["ServerName"] and len(line.split()) > 1), site.name)
        # No backslash in an f-string: harbor runs on Python 3.10
        scheme = "https" if re.search(r"(?m)^[ \t]*SSLEngine[ \t]+On", text) else "http"
        return f"{scheme}://{binding}"
    found = settings.load(system, site.site_root, environment)
    return f"{'http' if found.HTTPS == 'n' else 'https'}://{found.BINDING}"


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def login_link(system, name, environment="main", who="", now=None, ticket=""):
    """A one-time link that logs the environment's chosen Umbraco user in to the backoffice. ticket: for a Harbor AI session
    there (harbor/umbraco/ai.py), which the site gives back to Harbor"""
    site = site_named(system, name)
    user = backoffice_user(system, site.name, environment)
    if not user:
        raise Stop("No Umbraco user is chosen for the Backend button of this site.")
    # Where it runs, it must run the package: published before the package was added, the login link would lead
    # nowhere, and the Backend button opens the backoffice's own login instead
    if not runs_package(system, site, environment):
        raise Stop(f"{site.name} ({environment}) does not run the VNS.Harbor package yet: publish it.")
    keys = connection(system, site, environment)
    # The site where it runs must know the key, and where Harbor is: connected now when it does not yet
    try:
        written = json.loads(read_remote(system, site, environment, "vns-harbor.json") or "{}")
    except ValueError:
        written = {}
    if written.get("loginKey") != keys["login_key"] or written.get("harbor") and not reachable(written["harbor"]):
        connect(system, site.name, environment)
    now = time.time() if now is None else now
    payload = encode(json.dumps({"site": site.name, "environment": environment, "user": user, "exp": int(now) + LIFETIME,
                                 "nonce": secrets.token_hex(16), **({"ai": ticket} if ticket else {})}, separators=(",", ":")).encode())
    signature = encode(hmac.new(keys["login_key"].encode(), payload.encode(), hashlib.sha256).digest())
    log = system.path(f"{STATE}/{site.name}/backoffice-logins.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as stream:
        stream.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "who": who, "environment": environment,
                                 "user": user}) + "\n")
    return f"{address(system, site, environment)}/umbraco/vns-harbor/login?token={payload}.{signature}"


# ---- uSync's import, asked of the package after a sync (no restart)
IMPORT_WAIT = 30 * 60


def command_token(keys, site, environment, action, group, now=None):
    """A one-time command for the package, signed as a login link is; it has an action, so it is never a login"""
    now = time.time() if now is None else now
    payload = encode(json.dumps({"site": site, "environment": environment, "action": action, "group": group, "exp": int(now) + LIFETIME,
                                 "nonce": secrets.token_hex(16)}, separators=(",", ":")).encode())
    return f"{payload}.{encode(hmac.new(keys['login_key'].encode(), payload.encode(), hashlib.sha256).digest())}"


def command_keys(system, site, environment):
    """The keys a command for an environment is signed with, which the site there must know: connected now when it does not"""
    keys = connection(system, site, environment)
    try:
        written = json.loads(read_remote(system, site, environment, "vns-harbor.json") or "{}")
    except ValueError:
        written = {}
    if written.get("loginKey") != keys["login_key"]:
        connect(system, site.name, environment)
    return keys


# Who has access is chosen from the list the site itself gives (harbor/umbraco/access.py)
USERS_PACKAGE = "18.4.0.10"


def older_package(system, site, environment):
    """What lists the users of a site whose package is too old for it: a publish, where its project has another version
    than the one that runs, else an update too"""
    for project in system.path(site.site_root).glob("*.csproj"):
        wanted = re.search(r'<PackageReference\s+Include="VNS\.Harbor"\s+Version="([^"]+)"', project.read_text(errors="replace"), re.I)
        running = re.search(r'"VNS\.Harbor/([^"]+)"', read_remote(system, site, environment, f"{project.stem}.deps.json")) if wanted else None
        if running and running[1] != wanted[1]:
            return f"It still runs VNS.Harbor {running[1]}, and its project has {wanted[1]}: publish it, then its users are listed here."
    return f"It runs an older VNS.Harbor package: update it to {USERS_PACKAGE} or newer and publish, then its users are listed here."


def umbraco_users(system, name, environment="main", opener=None):
    """The users of an environment's Umbraco, asked of the VNS.Harbor package there with a command: [{key, name, email,
    login, groups, active, state, last_login, sections}], by name. Stop says why they cannot be listed"""
    import urllib.error
    import urllib.request
    site = site_named(system, name)
    if not runs_package(system, site, environment):
        raise Stop("It does not run the VNS.Harbor package yet: add it to the project and publish.")
    keys = command_keys(system, site, environment)
    base = address(system, site, environment)
    request = urllib.request.Request(f"{base}/umbraco/vns-harbor/users", method="POST", data=b"",
                                     headers={"User-Agent": "VNS-Harbor", "X-Harbor-Command": command_token(keys, site.name, environment, "users", "")})
    try:
        with (opener or urllib.request.build_opener()).open(request, timeout=20) as response:
            found = json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (404, 405):
            raise Stop(older_package(system, site, environment)) from None
        raise Stop("The site refused to list its users. Publish it, so it has its connection to Harbor, and try again." if error.code in (401, 403)
                   else f"The site could not list its users (HTTP {error.code}). Its log tells why.") from None
    except ValueError:
        # Its own page in place of an answer: the address is not known there
        raise Stop(older_package(system, site, environment)) from None
    except OSError as error:
        raise Stop(f"{base} did not answer: {getattr(error, 'reason', error)}") from None
    listed = found.get("users") if isinstance(found, dict) else None
    if not isinstance(listed, list):
        raise Stop(older_package(system, site, environment))
    text = lambda value: "".join(ch for ch in str(value or "") if ch.isprintable())[:200]  # noqa: E731
    users = [{"key": item["key"], "name": text(item.get("name")), "email": text(item.get("email")), "login": text(item.get("login")), "groups": [text(group) for group in item.get("groups") or []],
              "active": item.get("active") is not False,
              "state": item["state"] if item.get("state") in ("active", "disabled", "locked", "invited") else "active" if item.get("active") is not False else "disabled",
              # "" for never; None from a package that does not say
              "last_login": None if "lastLogin" not in item else item["lastLogin"] if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(item["lastLogin"])) else "",
              "sections": [text(section) for section in item.get("sections") or []]}
             for item in listed if isinstance(item, dict) and KEY.fullmatch(str(item.get("key")))]
    # Umbraco says Inactive of one who may log in and never has
    for user in users:
        if user["state"] == "active" and user["last_login"] == "":
            user["state"] = "inactive"
    return sorted(users, key=lambda item: (not item["active"], item["name"].lower(), item["email"].lower()))


def usync_import(system, name, environment, groups=("Settings",), label="", opener=None, sleep=time.sleep, wait=IMPORT_WAIT, ready_wait=0, names=False, action="import"):
    """uSync on an environment imports what was just synced to it, while it runs: the VNS.Harbor package there imports
    each group in turn (Settings, then Content for content, media and dictionary), as uSync's Import button does.
    True when it did, False when uSync could not import everything (told), None when it cannot be asked: the package
    there is older or missing, uSync is not there, or the site is not reached (told), so the caller does as before.
    ready_wait: seconds to wait for a site that was just started to answer (after a publish).
    names: each item changed is told by its name, for who made the change to see that it is among them.
    action: import (a group from the site's uSync folder), or export-content and import-content (its content as files in
    a folder of its own, for Harbor's AI: content())."""
    import urllib.error
    import urllib.request
    site = site_named(system, name)
    label = label or environment
    try:
        if not runs_package(system, site, environment):
            return None
        keys = command_keys(system, site, environment)
    except (OSError, RuntimeError, Stop) as error:
        system.warn(f"{label}: the import could not be asked for: {error}")
        return None
    base = address(system, site, environment)
    opener = opener or urllib.request.build_opener()

    def ask(path, method="GET", headers=None):
        request = urllib.request.Request(base + path, method=method, headers={"User-Agent": "VNS-Harbor", **(headers or {})},
                                         data=b"" if method == "POST" else None)
        with opener.open(request, timeout=30) as response:
            return response.status, json.loads(response.read() or b"{}")

    def start(group):
        """The import started; a site still starting is asked again until ready_wait has gone"""
        waited = 0
        while True:
            try:
                return ask("/umbraco/vns-harbor/import", "POST", {"X-Harbor-Command": command_token(keys, site.name, environment, action, group)})
            except urllib.error.HTTPError as error:
                if error.code not in (502, 503, 504) or waited >= ready_wait:
                    raise
                error.close()
            except (OSError, ValueError):
                if waited >= ready_wait:
                    raise
            sleep(3)
            waited += 3

    for group in groups:
        try:
            status, found = start(group)
        except urllib.error.HTTPError as error:
            # 404: a package from before the import; 409: no uSync there, or an import running already
            reason = ""
            try:
                reason = json.loads(error.read() or b"{}").get("error", "")
            except ValueError:
                pass
            error.close()
            if error.code == 409 and reason:
                system.warn(f"{label}: uSync could not {'export' if action == 'export-content' else 'import'} there: {reason}")
            # A package from before these two refuses them
            if error.code == 401 and action != "import":
                system.warn(f"{label}: its VNS.Harbor package is older and cannot do this: update the package and publish.")
            return None
        except (OSError, ValueError) as error:
            system.warn(f"{label}: {base} was not reached to import there: {getattr(error, 'reason', error)}")
            return None
        job = found.get("id", "") if status == 202 else ""
        if not re.fullmatch(r"[0-9a-f]{32}", job):
            return None
        waited = 0
        while True:
            try:
                _, found = ask(f"/umbraco/vns-harbor/import/{job}")
            except (OSError, ValueError) as error:
                system.warn(f"{label}: lost the import there: {getattr(error, 'reason', error)}; uSync's log in the backoffice tells how it went")
                return False
            if found.get("state") != "running":
                break
            if waited >= wait:
                system.warn(f"{label}: uSync still imports {group.lower()} after {wait // 60} minutes; its log in the backoffice tells how it ends")
                return False
            sleep(2)
            waited += 2
        what = "settings" if group == "Settings" else "content, media and dictionary"
        if found.get("state") == "failed":
            system.warn(f"{label}: uSync could not {'export' if action == 'export-content' else 'import'} the {what}: {found.get('error') or 'see its log in the backoffice'}")
            return False
        changed, failed = int(found.get("changed", 0)), int(found.get("failed", 0))
        if action == "export-content":
            system.say(f"{label}: uSync exported the {what}: {int(found.get('processed', 0))} files ({found.get('seconds', 0)} s), "
                       f"in {running_folder(system, site, environment)}/{CONTENT_FOLDER}")
            for problem in found.get("problems") or []:
                system.warn(f"{label}: {problem}")
            continue
        system.say(f"{label}: uSync imported the {what}: {changed} item{'' if changed == 1 else 's'} changed"
                   + (f", {failed} not imported" if failed else "") + f" ({found.get('seconds', 0)} s)")
        for item in (found.get("items") or []) if names else []:
            system.say(f"{label}: changed {item}")
        if not changed and not failed and "processed" not in found:
            system.warn(f"{label}: its VNS.Harbor package is older, and imports the settings only once until the site restarts. If something should have "
                        "changed: restart it and import again, or update the package and publish.")
        if failed:
            for problem in found.get("problems") or []:
                system.warn(f"{label}: {problem}")
            return False
    return True


def import_settings(system, name, environment="main"):
    """The settings in an environment's uSync folder (document types, data types, templates) imported while it runs, after
    its files were changed there: what Harbor's AI asks for. Refused where Umbraco does not write what is saved in the
    backoffice to those files, as they may be older than the site then and the import would undo what was saved"""
    site = site_named(system, name)
    if not runs_package(system, site, environment):
        raise Stop(f"{site.name} ({environment}) does not run the VNS.Harbor package: import in uSync in its backoffice.")
    saved = re.findall(r'"ExportOnSave"\s*:\s*"([^"]*)"', read_remote(system, site, environment, "appsettings.json"))
    if saved and saved[-1].lower() not in ("all", "settings"):
        raise Stop(f"uSync on {site.name} ({environment}) does not write what is saved in the backoffice to its files (ExportOnSave), so they may be "
                   "older than the site: nothing was imported. Change the main site and sync its settings, or import in uSync in the backoffice.")
    step = f"Import the settings of {site.name}" + (f" ({environment})" if environment != "main" else "")
    system.plan([step])
    system.step(step)
    done = usync_import(system, site.name, environment, ("Settings",), label=site.name if environment == "main" else f"{site.name} ({environment})", ready_wait=60, names=True)
    if done is None:
        raise Stop("Nothing was imported: uSync there could not be asked (the site is not answering, an import runs already, or it has no uSync).")
    if not done:
        raise Stop("Not everything was imported: see above.")


# Where the package exports a site's content to for Harbor's AI (UsyncContent.Folder), in the folder the site runs from
CONTENT_FOLDER = "umbraco/Data/TEMP/VNS.Harbor/content"


def content(system, name, action, environment="main"):
    """An environment's content (pages, media, dictionary) worked on as files while it runs, what Harbor's AI asks for:
    export writes it as it is now to a folder of its own, import takes in the files changed or added there since. The
    site's uSync folder is not used: its content may be old, or kept for a sync"""
    site = site_named(system, name)
    if not runs_package(system, site, environment):
        raise Stop(f"{site.name} ({environment}) does not run the VNS.Harbor package: make the change in its backoffice.")
    label = site.name if environment == "main" else f"{site.name} ({environment})"
    step = f"{'Export' if action == 'export' else 'Import'} the content of {label}"
    system.plan([step])
    system.step(step)
    done = usync_import(system, site.name, environment, ("Content",), label=label, ready_wait=60, names=True, action=f"{action}-content")
    if done is None:
        raise Stop(f"Nothing was {action}ed: uSync there could not be asked (see above, or the site is not answering, an import runs already, or it has no uSync).")
    if not done:
        raise Stop(f"Not everything was {action}ed: see above.")


def import_after_publish(system, name):
    """After the main site is published: the settings its uSync folder brought imported by uSync, as ImportAtStartup did
    before Harbor imported them itself (1.0.92). A site without uSync (its folder left behind, uSync itself taken out),
    or without the package, is left as it is, and nothing is said of it"""
    site = site_named(system, name)
    roots = {system.path(site.site_root), system.path(running_folder(system, site, "main"))}
    if not any(any(root.glob("uSync/*/")) for root in roots) or not uses_package(system, site) or not uses_usync(system, site):
        return
    if usync_import(system, site.name, "main", ("Settings",), label=site.name, ready_wait=180) is None:
        system.warn("uSync did not import the settings that came with this publish: import them in its backoffice "
                    "(the VNS.Harbor package 18.3.3.1 or newer does it by itself).")
